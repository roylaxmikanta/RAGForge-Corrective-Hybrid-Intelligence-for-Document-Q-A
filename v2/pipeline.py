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


def _passages(text):
    """Rejoin line wraps and keep a slide title with its first informative line."""
    text = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", text)
    text = re.sub(r"[•●▪◦►◆➢]", "\n• ", text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    block = ""
    for line in lines:
        if not line or re.fullmatch(r"(?:page\s*)?\d{1,4}(?:\s*/\s*\d+)?", line, re.I):
            continue
        if block and (re.search(r"[.!?।。！？]$", block) or line.startswith("•") or len(block) > 540):
            yield block
            block = ""
        block = (block + " " + line).strip()
    if block:
        yield block


def _sentences(docs):
    seen = set()
    for doc in docs:
        meta = doc.metadata
        parts = [s.strip() for block in _passages(doc.page_content)
                 for s in re.split(r"(?<=[.!?।。！？])\s+", block) if s.strip()]
        for i, s in enumerate(parts):
            if i + 1 < len(parts) and (s.endswith(":") or re.search(
                    r"\b(?:responsibilities|steps|tasks|requirements|as follows|duties)\.$", s, re.I)
                    or (len(s.split()) <= 9 and not re.search(r"[.!?।。！？]$", s)
                        and not s.startswith("•") and parts[i + 1].startswith("•"))):
                s += "\n" + parts[i + 1]
            key = (meta.get("doc_id"), s)
            if len(s) < 3 or key in seen:
                continue
            seen.add(key)
            yield {"file_name": meta["file_name"], "page": str(meta["page"] + 1),
                   "content": s, "doc_id": meta.get("doc_id")}


def _correct_terms(terms, vocabulary, trace):
    """Correct a single-letter typo only when the document suggests a unique word."""
    corrected = set()
    for word in sorted(terms):
        best = word
        if word not in vocabulary and word.isascii() and word.isalpha() and len(word) >= 5:
            matches = difflib.get_close_matches(word, vocabulary, n=2, cutoff=1 - 1 / len(word) - 1e-8)
            if len(matches) == 1:
                best = matches[0]
                trace.setdefault("fuzzy_matches", []).append(f"{word} → {best}")
        corrected.add(best)
    return corrected


def _candidate_score(text, words, terms, definition):
    overlap = terms & words
    extra = words - terms
    if not overlap or not extra:
        return None
    # Reject slide numbers, table-of-contents entries and questions repeated verbatim.
    if text.endswith(("?", "？")) or (all(w.isdigit() for w in extra) and
            re.search(r"\.{2,}\s*\d+$", text)):
        return None
    score = len(overlap) / len(terms)
    # Prefer text that explains the term over a title or a passing mention.
    explains = bool(re.search(r"\b(?:is|are|means|refers? to|defined as|describes?|identifies?|"
                              r"analy[sz]es?|assigns?|determines?|involves?|examines?|represents?)\b|"
                              r"হলো|হচ্ছে|বলে|कहते|है|[:—•]", text, re.I))
    detail = min(len(extra), 8) if definition else 0
    if definition and len(extra) < 2 and not explains and not re.search(r"\d", text):
        return None
    return score, int(explains) if definition else 0, detail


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
    terms = _terms(query) - {"define", "definition", "meaning", "describe", "mean", "please"}
    if not terms or not docs:
        return []
    comparison = is_comparison_query(query)
    definition = bool(re.search(r"\b(?:what (?:is|are)|define|definition|meaning|describe|explain)\b|কী|কি|क्या", query, re.I))
    rows = [(row, _terms(row["content"])) for row in _sentences(docs)]
    vocabulary = {w for _, words in rows for w in words}
    if len(terms) <= 12 and len(vocabulary) < 30000:
        terms = _correct_terms(terms, vocabulary, trace)

    def ranked(items):
        scored = []
        for row, words in items:
            rank = _candidate_score(row["content"], words, terms, definition)
            if rank:
                scored.append((rank, row))
        return sorted(scored, key=lambda pair: pair[0], reverse=True)

    candidates = ranked(rows)
    if not candidates:
        return []
    best = candidates[0][0][0]
    if best >= .75:
        trace["retrieval"] = "Ranked passage"
        candidates = [row for (coverage, _, _), row in candidates if coverage == best]
    elif best < .4:
        return []
    elif len(docs) > 24:
        result = hybrid_search(query, store.vector_store, store.bm25_index, k=5)
        if isinstance(result, tuple):
            result = result[0]
        trace["retrieval"] = "FAISS + BM25 + reranker"
        matches = [d for d, score in result if score >= 1.0]
        hits = ranked((row, _terms(row["content"])) for row in _sentences(matches))
        candidates = [row for (coverage, _, _), row in hits if coverage >= .4]
    else:
        trace["retrieval"] = "Cross-encoder"
        from langchain_core.documents import Document
        hits = rerank(query, [Document(page_content=row["content"], metadata=row)
                              for (coverage, _, _), row in candidates[:8] if coverage >= .4], top_k=3)
        candidates = [d.metadata for d, score in hits if score >= 1.0]
    selected = []
    for row in candidates:
        if not any(r["doc_id"] == row["doc_id"] for r in selected):
            selected.append(row)
        if len(selected) >= (6 if comparison else 3):
            break
    return selected


def _process_answer(rows, docs):
    """Render labelled input/output slides as prose. Keep the source lines for inspection."""
    if len(rows) != 1:
        return None
    row = rows[0]
    same_file = [d for d in docs if d.metadata.get("doc_id") == row["doc_id"]]
    for doc in same_file:
        if str(doc.metadata["page"] + 1) != row["page"]:
            continue
        raw = doc.page_content
        match = re.search(r"(?im)^([^\n]{3,70})\n\s*input\s*:\s*([^\n]+)\n\s*output\s*:\s*([^\n]+)", raw)
        if not match or not all(x.strip() in row["content"] for x in match.groups()):
            continue
        title, incoming, outgoing = [s.strip().strip("•. ") for s in match.groups()]
        def noun(text):
            text = re.sub(r"\s+[a-zA-Z]\s*=.*$", "", text).strip()
            text = re.sub(r"(?<=[a-z])\s+[A-Z]$", "", text)
            if text[:2].istitle():
                text = text[0].lower() + text[1:]
            if not re.match(r"(?:a|an|the|one|two|each|any|several|\d+)\b", text, re.I) and not text.endswith("s"):
                text = ("an " if text[:1].lower() in "aeiou" else "a ") + text
            return text
        if title.istitle():
            title = title.capitalize()
        explanation = f"{title} takes {noun(incoming)} as input and produces {noun(outgoing)}."
        row["content"] = match[0]
        # Add short, readable supporting text under a related heading from this PDF.
        anchors = _terms(title) & _terms(outgoing)
        for related in same_file:
            heading, _, body = related.page_content.partition("\n")
            if not anchors.intersection(_terms(heading)) or len(heading) > 65:
                continue
            sentences = re.split(r"(?<=\.)\s+", " ".join(body.split()))
            if not sentences or not re.match(r"^[A-Z][a-z]+s\b", sentences[0]):
                continue
            excerpt = " ".join(sentences[:2]).strip()
            if not 28 <= len(excerpt) <= 360 or not excerpt.endswith(".") or re.search(r"[=<>]", excerpt):
                continue
            rows.append(dict(row, page=str(related.metadata["page"] + 1), content=heading + "\n" + excerpt))
            explanation += "\n\n" + heading + " — " + excerpt
            break
        return [explanation]
    return None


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
        explanation = None
        if rows:
            route = "summary" if summary else "documents"
            explanation = _process_answer(rows, docs) if not summary and source == "en" else None
            lines = explanation or [r["content"] for r in rows]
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
                     verifier_result=("Structured explanation" if explanation else "Source excerpts" if rows else "Abstained"),
                     chunks=[dict(source=r["file_name"], page=r["page"], content=r["content"],
                                  grade="Retrieved") for r in rows])
        trace["timings_ms"]["total_ms"] = round((time.perf_counter() - start) * 1000)
        yield {"type": "result", "route": route, "sources": rows, "language": spoken,
               "requested_language": language, "translated": spoken != source and bool(rows),
               "is_fallback": False, "debug": trace}
        yield {"type": "done"}
    except Exception as exc:
        logger.warning("Answer unavailable (%s)", type(exc).__name__)
        yield {"type": "error", "message": "Could not check the document. Please retry."}
