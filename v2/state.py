"""Per-chat knowledge bases for RAGForge v2 (diagram block 1: Ingestion).

One FAISS vector index + one BM25 sparse index per chat_id, persisted under
``data/<chat_id>/`` so they survive a server restart and are loaded lazily on
first use. Every chunk carries metadata:
    chat_id, doc_id, file_name, page (0-based, internal), page_number (1-based),
    chunk_id, char_count
"""

import os
import re
import json
import uuid
import shutil
import logging
import threading

from langchain_community.vectorstores import FAISS

from rag.embeddings import get_embeddings
from rag.bm25 import BM25Index
from rag.loader import load_and_chunk_pdf

logger = logging.getLogger(__name__)

DATA_DIR = os.environ.get("RAGFORGE_DATA_DIR", "data")
_lock = threading.Lock()


def _safe(chat_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]", "_", chat_id) or "default"


def _chat_dir(chat_id: str) -> str:
    return os.path.join(DATA_DIR, _safe(chat_id))


class ChatStore:
    __slots__ = ("vector_store", "bm25_index", "documents")

    def __init__(self):
        self.vector_store = None
        self.bm25_index = None
        self.documents = []  # [{"doc_id","name","size","pages","chunks","status"}]

    def has_documents(self) -> bool:
        try:
            return self.vector_store is not None and len(self.vector_store.docstore._dict) > 0
        except Exception:
            return self.vector_store is not None

    def all_docs(self):
        return list(self.vector_store.docstore._dict.values()) if self.vector_store else []


class AppState:
    def __init__(self):
        self.chats = {}
        self.sessions = {}
        os.makedirs(DATA_DIR, exist_ok=True)
        logger.info("RAGForge v2 state ready (persisted per-chat under '%s').", DATA_DIR)

    def _meta_path(self, chat_id):
        return os.path.join(_chat_dir(chat_id), "meta.json")

    def _save(self, chat_id, cs):
        d = _chat_dir(chat_id)
        os.makedirs(d, exist_ok=True)
        if cs.vector_store is not None:
            cs.vector_store.save_local(d)
        with open(self._meta_path(chat_id), "w", encoding="utf-8") as f:
            json.dump(cs.documents, f)

    def _load(self, chat_id):
        d = _chat_dir(chat_id)
        if not os.path.isdir(d):
            return None
        cs = ChatStore()
        mp = self._meta_path(chat_id)
        if os.path.exists(mp):
            try:
                with open(mp, encoding="utf-8") as f:
                    cs.documents = json.load(f)
            except Exception:
                cs.documents = []
        try:
            emb = get_embeddings()
            cs.vector_store = FAISS.load_local(d, emb, allow_dangerous_deserialization=True)
            cs.bm25_index = BM25Index(cs.all_docs())
            logger.info("Loaded chat %s from disk (%d chunks, %d docs).",
                        chat_id, len(cs.all_docs()), len(cs.documents))
            return cs
        except Exception as e:
            logger.warning("Could not load chat %s: %s", chat_id, e)
            return None

    def get_chat(self, chat_id: str) -> ChatStore:
        with _lock:
            cs = self.chats.get(chat_id)
            if cs is None:
                cs = self._load(chat_id) or ChatStore()
                self.chats[chat_id] = cs
            return cs

    def history(self, chat_id):
        return self.sessions.setdefault(chat_id, [])

    def set_history(self, chat_id, hist):
        self.sessions[chat_id] = hist

    def drop_chat(self, chat_id):
        with _lock:
            self.chats.pop(chat_id, None)
            self.sessions.pop(chat_id, None)
            d = _chat_dir(chat_id)
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)

    def has_any_documents(self) -> bool:
        with _lock:
            for cs in self.chats.values():
                if cs.has_documents():
                    return True
            if os.path.isdir(DATA_DIR):
                return any(os.path.isdir(os.path.join(DATA_DIR, n)) for n in os.listdir(DATA_DIR))
            return False

    def add_documents(self, chat_id, files):
        """files: list of (path, name, size). Returns list of per-file meta dicts."""
        with _lock:
            cs = self.chats.get(chat_id) or self._load(chat_id) or ChatStore()
            self.chats[chat_id] = cs
            emb = get_embeddings()
            out = []
            for path, name, size in files:
                chunks = load_and_chunk_pdf(path)
                if not chunks:
                    out.append({"doc_id": None, "file_name": name, "size": int(size or 0),
                                "pages": 0, "chunks": 0, "status": "error",
                                "message": "No extractable text. This looks scanned — run OCR first."})
                    continue
                doc_id = uuid.uuid4().hex
                for i, ch in enumerate(chunks):
                    pg0 = ch.metadata.get("page", 0)
                    ch.metadata.update({
                        "chat_id": chat_id, "doc_id": doc_id, "file_name": name,
                        "source": name, "page": pg0, "page_number": pg0 + 1,
                        "chunk_id": f"{doc_id}:{i}", "char_count": len(ch.page_content),
                    })
                if cs.vector_store is None:
                    cs.vector_store = FAISS.from_documents(chunks, emb)
                    cs.bm25_index = BM25Index(chunks)
                else:
                    cs.vector_store.add_documents(chunks)   # incremental add (no full rebuild)
                    cs.bm25_index.add_documents(chunks)
                pages = len({c.metadata.get("page", 0) for c in chunks})
                meta = {"doc_id": doc_id, "name": name, "file_name": name,
                        "size": int(size or 0), "pages": pages, "chunks": len(chunks), "status": "ready"}
                cs.documents.append(meta)
                out.append(meta)
                logger.info("Indexed '%s' (doc_id=%s) into chat %s: %d chunks, %d pages.",
                            name, doc_id, chat_id, len(chunks), pages)
            self._save(chat_id, cs)
            return out

    def remove_document(self, chat_id, doc_id):
        with _lock:
            cs = self.chats.get(chat_id) or self._load(chat_id)
            if cs is None or cs.vector_store is None:
                return 0
            remaining = [d for d in cs.all_docs() if d.metadata.get("doc_id") != doc_id]
            emb = get_embeddings()
            if remaining:
                cs.vector_store = FAISS.from_documents(remaining, emb)  # rebuild without doc
                cs.bm25_index = BM25Index(remaining)                    # rebuild BM25 from remaining
            else:
                cs.vector_store = None
                cs.bm25_index = None
            cs.documents = [d for d in cs.documents if d.get("doc_id") != doc_id]
            self.chats[chat_id] = cs
            self._save(chat_id, cs)
            logger.info("Removed doc_id=%s from chat %s (%d chunks remain).", doc_id, chat_id, len(remaining))
            return len(cs.documents)


state = AppState()