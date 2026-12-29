"""RAGForge v2 orchestration — diagram-driven, typo-tolerant, small-doc aware.

Fixes:
  * fuzzy intent detection (difflib) + LLM intent classifier second layer
  * small-document shortcut (<=30 chunks or <=12k chars) -> full text to LLM,
    skipping retrieval/rerank/CRAG for summary & generic questions
  * summary map-reduce for large docs (never top-k similarity)
  * CRAG never falls back to General Knowledge when documents exist;
    low-after-retries -> honest "Documents (no match)" + suggested questions
  * General Knowledge only when the chat has no documents (or intent=unrelated)
"""

import json
import logging
import time
import difflib

from rag.chain import retrieve, generate_stream, fallback_stream, rewrite_query
from rag.retriever import is_comparison_query
from rag.vector_store import similarity_search
from rag.answer_verifier import verify_answer
from rag.llm import get_llm
from config import MEMORY_WINDOW, FALLBACK_THRESHOLD

logger = logging.getLogger("ragforge.v2.pipeline")

SUMMARY_WORDS = ["summary", "summarize", "summarise", "overview", "brief", "gist", "tldr",
                 "points", "takeaways", "describe"]
SUMMARY_PHRASES = ["what is this about", "what is this document about", "key points",
                   "key takeaways", "explain this document", "high level"]
DOC_WORDS = ["pdf", "document", "doc", "file", "resume", "cv", "paper", "report",
             "uploaded", "attachment", "compare", "difference", "vs", "versus", "match", "against"]
FOLLOWUP_PATTERNS = ["explain that", "simpler", "simplify", "shorter", "more detail",
                     "that again", "in other words", "rephrase", "expand on that", "why?",
                     "how so", "translate that", "elaborate"]
# vague commands that, with documents present, mean "about my document"
VAGUE = {"write", "explain", "describe", "give", "tell", "show", "summarize", "summarise",
         "summary", "details", "detail", "more", "it", "this", "that", "document", "doc",
         "pdf", "file", "about", "me", "my", "a", "an", "the", "please", "can", "you", "what"}

SMALL_MAX_CHUNKS = 30
SMALL_MAX_CHARS = 12000


def _norm(q):
    return "".join(c if c.isalnum() or c.isspace() else " " for c in (q or "").lower()).split()


def _fuzzy(token, words, cutoff=0.75):
    if token in words:
        return token
    m = difflib.get_close_matches(token, words, n=1, cutoff=cutoff)
    return m[0] if m else None


def _summary_hit(tokens, joined):
    for t in tokens:
        if _fuzzy(t, SUMMARY_WORDS):
            return True
    for p in SUMMARY_PHRASES:
        if p in joined or difflib.SequenceMatcher(None, joined, p).ratio() >= 0.8:
            return True
    return False


def _doc_hit(tokens, joined, names):
    if any(n and n.lower() in joined for n in names):
        return True
    return any(_fuzzy(t, DOC_WORDS) for t in tokens)


def _llm_intent(query, recent):
    """Second-layer classifier -> summary|qa|compare|followup|unrelated."""
    try:
        hist = "\n".join(f"Q: {t.get('question')}\nA: {(t.get('answer') or '')[:200]}" for t in (recent or [])[-3:])
        msgs = [
            ("system", "Classify the user's request into exactly one intent. Output ONLY compact JSON "
                       '{"intent":"summary|qa|compare|followup|unrelated"}. '
                       "summary=overall doc summary/overview; qa=specific question about content; "
                       "compare=compare/match multiple docs; followup=refers to previous answer; "
                       "unrelated=clearly not about any document (e.g. general trivia)."),
            ("human", f"Conversation:\n{hist}\n\nRequest: {query}"),
        ]
        c = get_llm().invoke(msgs).content.strip().strip("`")
        if c.startswith("json"):
            c = c[4:]
        intent = json.loads(c).get("intent", "qa")
        return intent if intent in ("summary", "qa", "compare", "followup", "unrelated") else "qa"
    except Exception as e:
        logger.warning("Intent classifier failed (%s)", type(e).__name__)
        return "qa"


def detect_route(query, store, recent):
    """Return dict: route, reason, intent, fuzzy, normalized."""
    q = query or ""
    joined = " ".join(_norm(q))
    tokens = _norm(q)
    names = [d.get("name", "") for d in store.documents if d.get("name")]
    has_docs = store.has_documents()
    fuzzy = [t for t in tokens if _fuzzy(t, SUMMARY_WORDS + DOC_WORDS)]

    if not has_docs:
        return {"route": "general_knowledge", "reason": "no documents in chat",
                "intent": "unrelated", "fuzzy": fuzzy, "normalized": joined}

    if _summary_hit(tokens, joined):
        return {"route": "summary", "reason": "summary keyword (fuzzy)", "intent": "summary",
                "fuzzy": fuzzy, "normalized": joined}

    if _doc_hit(tokens, joined, names):
        intent = "compare" if is_comparison_query(q) else "qa"
        return {"route": "documents", "reason": "document keyword/filename", "intent": intent,
                "fuzzy": fuzzy, "normalized": joined}

    # vague command with no topic -> about my document
    if tokens and all(t in VAGUE for t in tokens):
        return {"route": "summary", "reason": "vague command -> about document", "intent": "summary",
                "fuzzy": fuzzy, "normalized": joined}

    intent = _llm_intent(q, recent)
    # Small classifiers sometimes turn specific factual questions into a summary.
    # Explicit summary phrases and vague requests were already handled above.
    if intent == "summary" and tokens and tokens[0] in {"what", "when", "where", "which", "who", "how"}:
        intent = "qa"
    if intent == "summary":
        route = "summary"
    elif intent == "compare":
        route = "documents"
    elif intent == "followup" and any(t.get("answer") and not t.get("is_fallback") for t in (recent or [])):
        route = "follow_up"
    elif intent == "unrelated":
        route = "general_knowledge"
    else:
        route = "documents"
    return {"route": route, "reason": f"llm intent={intent}", "intent": intent,
            "fuzzy": fuzzy, "normalized": joined}


def _llm_stream(messages):
    for ch in get_llm().stream(messages):
        if ch.content:
            yield ch.content


def _group_by_file(store):
    by = {}
    for d in store.all_docs():
        by.setdefault(d.metadata.get("file_name", "document"), []).append(d)
    for f in by:
        by[f].sort(key=lambda d: (d.metadata.get("page", 0), d.metadata.get("chunk_id", "")))
    return by


def _full_text(store, target=None):
    by = _group_by_file(store)
    files = [target] if target else list(by.keys())
    parts, sources = [], []
    for f in files:
        docs = by[f]
        pages = sorted({d.metadata.get("page", 0) for d in docs})
        pr = f"{pages[0] + 1}-{pages[-1] + 1}" if pages else "?"
        text = "\n\n".join(f"[p.{d.metadata.get('page', 0) + 1}] {d.page_content}" for d in docs)
        parts.append(f"===== {f} (pages {pr}) =====\n{text}")
        sources.append({"file_name": f, "source": f, "page": pr, "content": text[:200] + ("..." if len(text) > 200 else "")})
    return "\n\n".join(parts), sources, files


def _small_summary(store, query):
    text, sources, files = _full_text(store)
    yield {"type": "summary_meta", "sources": sources}
    yield {"type": "status", "message": "Small document — summarizing full text..."}
    if len(files) == 1:
        prompt = f"Summarize the document '{files[0]}' in a clear, structured way (sections/bullets). Use only the text.\n\n{text}"
    else:
        prompt = ("Summarize each document under its own file-name heading, with page ranges. Use only the text.\n\n" + text)
    for tok in _llm_stream([("system", "You are a precise summarizer; cite file names and page ranges; never invent facts."),
                            ("human", prompt)]):
        yield {"type": "token", "content": tok}


def _small_qa(store, query, recent):
    text, sources, files = _full_text(store)
    yield {"type": "summary_meta", "sources": sources}
    yield {"type": "status", "message": "Small document — answering from full text..."}
    msgs = [("system", "Answer only from the provided document text. Cite [file, p. X] inline. If insufficient, say so."),
            ("human", f"Document text:\n{text}\n\nQuestion: {query}")]
    if recent:
        msgs = [("system", msgs[0][1])] + [m for t in recent[-3:] for m in (("human", t.get("question", "")), ("ai", (t.get("answer") or "")[:300]))] + [("human", f"Document text:\n{text}\n\nQuestion: {query}")]
    for tok in _llm_stream(msgs):
        yield {"type": "token", "content": tok}


def _large_summary(store, query):
    by = _group_by_file(store)
    q = query.lower()
    target = next((n for n in by if n and n.lower() in q), None)
    files = [target] if target else list(by.keys())
    sources, sections = [], []
    for f in files:
        docs = by[f]
        pages = sorted({d.metadata.get("page", 0) for d in docs})
        pr = f"{pages[0] + 1}-{pages[-1] + 1}" if pages else "?"
        yield {"type": "status", "message": f"Summarizing {f} (pages {pr})..."}
        batches = []
        for i in range(0, len(docs), 5):
            text = "\n\n".join(f"[p.{d.metadata.get('page', 0) + 1}] {d.page_content}" for d in docs[i:i + 5])
            try:
                batches.append(get_llm().invoke([("system", "Summarize excerpts faithfully; keep key facts."),
                                                 ("human", f"Bullet summary:\n\n{text}")]).content.strip())
            except Exception as e:
                logger.error("Summary batch failed (%s)", type(e).__name__)
        merged = "\n".join(f"- {b}" for b in batches) or "(no text)"
        sections.append((f, pr, merged))
        sources.append({"file_name": f, "source": f, "page": pr, "content": merged[:200]})
    yield {"type": "summary_meta", "sources": sources}
    yield {"type": "status", "message": "Composing summary..."}
    if len(sections) == 1:
        fn, pr, m = sections[0]
        prompt = f"Write a structured summary of '{fn}' (pages {pr}). Use only these notes:\n\n{m}"
    else:
        prompt = "Write a combined summary with a heading per file name and page ranges. Notes:\n\n" + "\n\n".join(f"### {fn} (pages {pr})\n{m}" for fn, pr, m in sections)
    for tok in _llm_stream([("system", "Precise summarizer; cite file names and page ranges."), ("human", prompt)]):
        yield {"type": "token", "content": tok}


def _documents_route(query, store, recent):
    bm25 = vector = None
    try:
        if store.bm25_index:
            bm25 = len(store.bm25_index.search(query, k=20))
        if store.vector_store is not None:
            vector = len(similarity_search(store.vector_store, query, k=20))
    except Exception:
        pass
    attempts, q = [], query
    context, sources, conf, debug = retrieve(q, store.vector_store, store.bm25_index)
    attempts.append({"query": q, "confidence": conf[0], "chunks": len(context)})
    retries = 0
    while (not context or conf[0] < FALLBACK_THRESHOLD or conf[1] == "Low") and retries < 2:
        retries += 1
        q = rewrite_query(query, recent)
        context, sources, conf, nd = retrieve(q, store.vector_store, store.bm25_index)
        if nd:
            nd["original_pass"] = debug; nd["rewritten_query"] = q; debug = nd
        attempts.append({"query": q, "confidence": conf[0], "chunks": len(context)})
    debug = debug or {}
    reranked = [{"file": c.get("source"), "page": c.get("page"), "score": c.get("score"),
                 "grade": (c.get("grade") or {}).get("label") if isinstance(c.get("grade"), dict) else c.get("grade")}
                for c in debug.get("chunks", [])]
    debug.update({"bm25_hits": bm25, "vector_hits": vector, "attempts": attempts, "retries": retries,
                  "multi_doc": is_comparison_query(query), "reranked": reranked})
    ok = bool(context) and conf[0] >= FALLBACK_THRESHOLD and conf[1] != "Low"
    return {"context": context, "sources": sources, "confidence": conf, "debug": debug, "ok": ok,
            "rewrites": [a["query"] for a in attempts[1:]]}


def _suggest_questions(store):
    text, _, files = _full_text(store)
    snippet = text[:2500]
    try:
        c = get_llm().invoke([("system", 'Generate 3 short questions the user could ask about this document. Output ONLY a JSON array of strings.'),
                              ("human", snippet)]).content.strip().strip("`")
        if c.startswith("json"):
            c = c[4:]
        qs = json.loads(c)
        if isinstance(qs, list) and qs:
            return qs[:3]
    except Exception:
        pass
    return ["What are the key responsibilities?", "What qualifications are required?", "Summarize the main points."]


def run_chat(chat_id, question, store, history):
    recent = history[-MEMORY_WINDOW:] if history else None
    t0 = time.time(); timings = {}
    decision = detect_route(question, store, recent)
    route, reason = decision["route"], decision["reason"]
    total_chunks = len(store.all_docs())
    total_chars = sum(len(d.page_content) for d in store.all_docs())
    small = total_chunks <= SMALL_MAX_CHUNKS or total_chars <= SMALL_MAX_CHARS
    doc_names = [d.get("name") for d in store.documents]

    yield {"type": "status", "message": f"Route: {route} · {total_chunks} chunks · small={small}"}

    answer_parts, sources = [], []
    confidence = [0.0, "Low", "\U0001F534"]
    final_route = route
    verifier = None
    debug = {"route": route, "router_reason": reason, "chat_id": chat_id, "documents": doc_names,
             "chunks_in_index": total_chunks, "normalized_question": decision["normalized"],
             "fuzzy_matches": decision["fuzzy"], "intent": decision["intent"], "small_doc": small,
             "bm25_hits": None, "vector_hits": None, "rrf_top": None, "multi_doc": False,
             "reranked": [], "crag_grade": None, "rewrites": [], "retries": 0,
             "verifier_result": None, "chunks": [], "confidence_score": 0.0,
             "num_chunks_retrieved": 0, "timings_ms": timings}

    try:
        if route == "general_knowledge":
            yield {"type": "status", "message": "Answering from general knowledge."}
            if total_chunks:
                note = "I couldn't find a document match for this question. Answering from general knowledge.\n\n"
                answer_parts.append(note)
                yield {"type": "token", "content": note}
            for tok in fallback_stream(question, recent):
                answer_parts.append(tok); yield {"type": "token", "content": tok}
            confidence = [100.0, "High", "\U0001F7E2"]

        elif route == "follow_up":
            yield {"type": "status", "message": "Follow-up — answering from the conversation."}
            for tok in fallback_stream(question, recent):
                answer_parts.append(tok); yield {"type": "token", "content": tok}
            confidence = [100.0, "High", "\U0001F7E2"]

        elif route == "summary":
            gen = _small_summary(store, question) if small else _large_summary(store, question)
            got = []
            for ev in gen:
                if ev["type"] == "summary_meta":
                    got = ev["sources"]
                elif ev["type"] == "token":
                    answer_parts.append(ev["content"]); yield ev
                else:
                    yield ev
            sources = got
            confidence = [95.0, "High", "\U0001F7E2"]
            debug["crag_grade"] = "Skipped (summary)"

        else:  # documents
            if small:
                # small-doc shortcut: full text, no retrieval/CRAG
                got = []
                for ev in _small_qa(store, question, recent):
                    if ev["type"] == "summary_meta":
                        got = ev["sources"]
                    elif ev["type"] == "token":
                        answer_parts.append(ev["content"]); yield ev
                    else:
                        yield ev
                sources = got
                confidence = [90.0, "High", "\U0001F7E2"]
                debug["crag_grade"] = "Skipped (small doc)"
                debug["num_chunks_retrieved"] = total_chunks
                final_route = "documents"
            else:
                t = time.time()
                res = _documents_route(question, store, recent)
                timings["retrieval_ms"] = int((time.time() - t) * 1000)
                context, sources, confidence = res["context"], res["sources"], list(res["confidence"])
                debug.update(res["debug"]); debug["confidence_score"] = confidence[0]
                debug["num_chunks_retrieved"] = len(context); debug["rrf_top"] = len(context)
                debug["crag_grade"] = confidence[1]; debug["rewrites"] = res["rewrites"]
                if res["ok"]:
                    yield {"type": "status", "message": "Generating answer from documents..."}
                    for tok in generate_stream(question, context, recent):
                        answer_parts.append(tok); yield {"type": "token", "content": tok}
                    verifier = verify_answer(question, context, "".join(answer_parts))
                    debug["verifier_result"] = verifier
                    if verifier == "FAIL":
                        answer_parts = []
                        for tok in generate_stream(question, context, recent):
                            answer_parts.append(tok); yield {"type": "token", "content": tok}
                    final_route = "documents"
                else:
                    # honest no-match (docs exist) — NEVER general knowledge
                    final_route = "documents_no_match"
                    qs = _suggest_questions(store)
                    msg = (f"I couldn't find an answer in your documents. I searched {total_chunks} chunks "
                           f"across {len(doc_names)} file(s): {', '.join(doc_names)}.\n\n"
                           "Try one of these:\n" + "\n".join(f"- {q}" for q in qs))
                    yield {"type": "status", "message": "Low quality after retries — honest no-match."}
                    yield {"type": "token", "content": msg}
                    answer_parts.append(msg)
                    sources = []
                    confidence = [0.0, "Low", "\U0001F534"]

        answer = "".join(answer_parts)
        history.append({"question": question, "answer": answer, "sources": sources,
                        "confidence": list(confidence), "is_fallback": final_route == "general_knowledge",
                        "route": final_route})
        timings["total_ms"] = int((time.time() - t0) * 1000)
        debug["route"] = final_route
        debug["confidence_score"] = confidence[0]
        logger.info("DONE chat=%s route=%s crag=%s retries=%d total_ms=%d",
                    chat_id, final_route, debug["crag_grade"], debug["retries"], timings["total_ms"])
        yield {"type": "result", "route": final_route, "sources": sources,
               "confidence": {"score": confidence[0], "label": confidence[1]},
               "is_fallback": final_route == "general_knowledge", "debug": debug}
        yield {"type": "done"}
    except Exception as e:
        logger.warning("Chat failed (%s)", type(e).__name__)
        message = ("Model quota reached. Please try again later." if (getattr(e, "status_code", None) == 429 or
                   "Quota" in type(e).__name__)
                   else "Unable to generate an answer. Please try again later.")
        yield {"type": "error", "message": message}
