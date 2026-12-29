"""Evidence-first answers. Only source passages and their translations reach the client."""
from collections import Counter, defaultdict
import difflib
import logging
import math
import re
import time
import unicodedata

from rag.retriever import hybrid_search, is_comparison_query
from rag.reranker import rerank
from rag.llm import get_llm
from v2.voice import language_of, translate

logger = logging.getLogger(__name__)
SUMMARY = ("summary", "summarize", "summarise", "overview", "takeaways", "tldr")
STOP = set("""the a an on at are did does do should must would may will could is was what who when
where which why how and or to that this it for can you of in with has have from there tell
me about please document documents pdf file report uploaded according explain give show
my your as any be by detail details more listed mentioned compare between both
কি কী কত কখন কে কোথায় এবং এর এই আছে আমার আমাকে বলুন নথি
है हैं क्या कौन कब का की के में और""".split())
ALIASES = {"leaves": "depart", "leave": "depart", "departure": "depart", "departs": "depart",
           "harbour": "harbor", "costs": "cost", "price": "cost", "opens": "open",
           "opening": "open", "closes": "close", "closing": "close", "password": "code"}
NO_MATCH = "I couldn't find an answer in your PDFs. Try a more specific question or add a relevant document."


def _terms(text):
    # Retain combining marks in Indic scripts.
    raw = "".join(c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
                  for c in text.casefold())
    return {ALIASES.get(t, t) for t in raw.split() if t not in STOP}


def _summary(query):
    words = query.lower().split()
    return (any(difflib.get_close_matches(t, SUMMARY, n=1, cutoff=.76) for t in words[:24])
            or any(p in query.lower() for p in ("key points", "what is this about", "explain this document",
                "explan this document", "সারাংশ", "সংক্ষেপে", "सारांश", "सारांशित")))


def _sentences(docs):
    seen = set()
    for doc in docs:
        meta = doc.metadata
        sentences = re.split(r"(?<=[.!?।。！？])\s+|\n+", doc.page_content)
        for i, s in enumerate(sentences):
            s = s.strip()
            if i + 1 < len(sentences) and (s.endswith(":") or re.search(
                    r"\b(?:responsibilities|steps|tasks|requirements|as follows|duties)\.$", s, re.I)):
                s += " " + sentences[i + 1].strip()
            key = (meta.get("doc_id"), s)
            if len(s) < 3 or key in seen:
                continue
            seen.add(key)
            yield {"file_name": meta["file_name"], "page": str(meta["page"] + 1),
                   "content": s, "doc_id": meta.get("doc_id")}


def _highlights(docs):
    """Choose representative original sentences per file, retaining page numbers."""
    groups = defaultdict(list)
    for item in _sentences(docs):
        groups[item["doc_id"]].append(item)
    selected = []
    for rows in groups.values():
        counts = Counter(t for row in rows for t in _terms(row["content"]))
        def importance(row):
            terms = _terms(row["content"])
            return sum(math.log1p(counts[t]) for t in terms) / max(1, len(terms)) ** .65
        candidates = sorted(rows, key=importance, reverse=True)[:8]
        chosen = candidates[:2]
        if len(candidates) > 4 and len(groups) <= 2:
            # Only let the model select from existing evidence. Discard free-form text.
            choices = "\n".join(f"{n}. {row['content'][:260]}" for n, row in enumerate(candidates, 1))
            try:
                raw = get_llm().invoke([("system", "Choose two central sentences. Return their two numbers only."),
                                        ("human", choices)]).content.strip()
                match = re.fullmatch(r"([1-8])[, ]+\s*([1-8])", raw)
                if match and max(map(int, match.groups())) <= len(candidates):
                    chosen = [candidates[int(i) - 1] for i in match.groups()]
            except Exception as exc:
                logger.warning("Summary ranking unavailable (%s)", type(exc).__name__)
        selected.extend(row for row in rows if row in chosen)
    return selected


def _evidence(query, store, docs, trace):
    terms = _terms(query)
    if not terms:
        return []
    comparison = is_comparison_query(query)
    # A clear lexical match needs neither a model round trip nor an embedding index.
    def ranked(source):
        scored = []
        for row in _sentences(source):
            overlap = terms & _terms(row["content"])
            if overlap:
                scored.append((len(overlap) / len(terms), row))
        return sorted(scored, key=lambda pair: pair[0], reverse=True)

    candidates = ranked(docs)
    if candidates and candidates[0][0] >= .75:
        trace["retrieval"] = "Direct passage"
        best = candidates[0][0]
        candidates = [row for score, row in candidates if score == best]
    elif len(docs) > 24:
        result = hybrid_search(query, store.vector_store, store.bm25_index, k=5)
        if isinstance(result, tuple):
            result = result[0]
        trace["retrieval"] = "FAISS + BM25 + reranker"
        matches = [d for d, score in result if score >= 1.0]
        candidates = [row for score, row in ranked(matches) if score >= .4]
    elif candidates:
        trace["retrieval"] = "Cross-encoder"
        from langchain_core.documents import Document
        hits = rerank(query, [Document(page_content=row["content"], metadata=row)
                              for score, row in candidates[:8] if score >= .4], top_k=3)
        candidates = [d.metadata for d, score in hits if score >= 1.0]
    selected = []
    for row in candidates:
        if not any(r["doc_id"] == row["doc_id"] for r in selected):
            selected.append(row)
        if len(selected) >= (6 if comparison else 3):
            break
    return selected


def _numbers(text):
    return re.findall(r"\d+", "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text))


def _faithful(before, after):
    codes = re.findall(r"(?<!\w)(?=[A-Za-z0-9_-]*[0-9])(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]+", before)
    return bool(after) and _numbers(before) == _numbers(after) and all(code in after for code in codes)


def _localize(lines, source, language):
    if source == language:
        return lines, source
    try:
        if len(lines) > 30 or any(len(line) > 1800 for line in lines):
            return lines, source
        result = translate(lines, source, language)
        if (len(result) == len(lines) and all(_faithful(before, out) for before, out in zip(lines, result))):
            return result, language
    except Exception as exc:
        logger.warning("Translation unavailable (%s)", type(exc).__name__)
    return lines, source


def run_chat(chat_id, question, store, history, language=None):
    start = time.perf_counter()
    docs = store.all_docs()
    language = language or language_of(question)
    source = language_of(" ".join(d.page_content[:180] for d in docs[:3]))
    trace = {"chunks_in_index": len(docs), "retrieval": "Direct passage", "timings_ms": {}}
    yield {"type": "status", "message": "Checking your PDFs…"}
    try:
        query = question.strip()
        if history and re.match(r"^(explain that|more detail|what about it|tell me more|simplify|repeat)\b", query, re.I):
            query = history[-1]["question"]
        if docs and source != language:
            query = _localize([query], language, source)[0][0]
        summary = _summary(query) or _summary(question)
        if summary:
            trace["retrieval"] = "Extractive summary"
            rows = _highlights(docs)
        else:
            rows = _evidence(query, store, docs, trace)
        trace["timings_ms"]["retrieval_ms"] = round((time.perf_counter() - start) * 1000)
        route = "documents_no_match"
        if rows:
            route = "summary" if summary else "documents"
            lines = [r["content"] for r in rows]
            lines, spoken = _localize(lines, source, language)
            if len(lines) > 1:
                lines = [f"- {r['file_name']} (p. {r['page']}) — {line}" for r, line in zip(rows, lines)]
        else:
            lines, spoken = _localize([NO_MATCH if docs else "Upload a PDF to ask about it."], "en", language)
        if language != spoken:
            yield {"type": "status", "message": "Translation unavailable. Showing the original passage."}
        answer = "\n".join(lines)
        yield {"type": "token", "content": answer}
        trace.update(route=route, intent="summary" if summary else "qa", normalized_question=query,
                     crag_grade="Matched" if rows else "No evidence", num_chunks_retrieved=len(rows),
                     verifier_result="Source excerpts" if rows else "Abstained",
                     chunks=[dict(source=r["file_name"], page=r["page"], content=r["content"],
                                  grade="Correct") for r in rows])
        trace["timings_ms"]["total_ms"] = round((time.perf_counter() - start) * 1000)
        yield {"type": "result", "route": route, "sources": rows, "language": spoken,
               "requested_language": language, "translated": spoken != source and bool(rows),
               "is_fallback": False, "debug": trace}
        yield {"type": "done"}
    except Exception as exc:
        logger.warning("Answer unavailable (%s)", type(exc).__name__)
        yield {"type": "error", "message": "Could not check the document. Please retry."}
