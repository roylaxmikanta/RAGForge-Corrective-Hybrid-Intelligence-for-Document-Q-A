"""Account-scoped encrypted chat records. Rebuild search indexes in memory."""
from collections import OrderedDict
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid
import zlib

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from langchain_core.documents import Document
from langchain_community.vectorstores import FAISS

from rag.bm25 import BM25Index
from rag.embeddings import get_embeddings
from rag.loader import load_and_chunk_pdf


def _now():
    return int(time.time() * 1000)


def _new(chat_id, name):
    return dict(id=chat_id, title=name, pinned=False, createdAt=_now(), updatedAt=_now(),
                messages=[], documents=[], chunks=[])


class ChatStore:
    """Immutable snapshot for a single generation, independent of subsequent edits."""

    def __init__(self, record):
        self.documents = record["documents"]
        self._chunks = [Document(**chunk) for chunk in record["chunks"]]
        self._vector_store = None
        self._bm25 = None
        self._index_lock = threading.Lock()

    @property
    def vector_store(self):
        with self._index_lock:
            if self._chunks and self._vector_store is None:
                self._vector_store = FAISS.from_documents(self._chunks, get_embeddings())
            return self._vector_store

    @property
    def bm25_index(self):
        with self._index_lock:
            if self._chunks and self._bm25 is None:
                self._bm25 = BM25Index(self._chunks)
            return self._bm25

    def has_documents(self):
        return bool(self._chunks)

    def all_docs(self):
        return self._chunks


class AppState:
    def __init__(self, root, secret):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.cipher = Fernet(secret)
        self.lock = threading.RLock()
        self.chats = OrderedDict()
        self.revoked = set()

    def check_storage(self):
        """Verify create, overwrite, read and delete before accepting traffic."""
        key = uuid.uuid4().hex * 2 + "_" + uuid.uuid4().hex * 2
        record = _new("probe", "probe")
        try:
            self._save(key, record)
            record["title"] = "ready"
            self._save(key, record)
            if self._read(key)["title"] != "ready":
                raise RuntimeError("Storage check failed")
        finally:
            self.drop_chat(key)

    def _path(self, key):
        if not re.fullmatch(r"[0-9a-f]{64}_[0-9a-f]{64}", key):
            raise ValueError("Invalid account or chat")
        owner, chat = key.split("_")
        return self.root / owner / (chat + ".rf")

    def _read(self, key):
        try:
            raw = self._path(key).read_bytes()
        except FileNotFoundError:
            return None
        try:
            record = json.loads(zlib.decompress(self.cipher.decrypt(raw)))
            if record.pop("key") == key:
                return record
        except (InvalidToken, ValueError, KeyError, zlib.error):
            pass
        raise HTTPException(503, "Cannot open saved data. Please contact the administrator.")

    def _save(self, key, record):
        if key.split("_", 1)[0] in self.revoked:
            raise HTTPException(401, "Session ended.")
        path = self._path(key)
        path.parent.mkdir(exist_ok=True)
        record["updatedAt"] = _now()
        raw = json.dumps(dict(record, key=key), ensure_ascii=False).encode()
        encrypted = self.cipher.encrypt(zlib.compress(raw, 3))
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_bytes(encrypted)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

    def history(self, owner):
        with self.lock:
            items = []
            for path in (self.root / owner).glob("*.rf"):
                record = self._read(owner + "_" + path.stem)
                if record is not None:
                    del record["chunks"]
                    items.append(record)
            return sorted(items, key=lambda item: item["updatedAt"], reverse=True)

    def update(self, key, changes):
        with self.lock:
            record = self._read(key)
            if record is None:
                raise HTTPException(404, "No such chat.")
            if "message_id" in changes:
                target = next((m for m in record["messages"] if m["id"] == changes["message_id"]
                               and m["role"] == "assistant"), None)
                if target is None:
                    raise HTTPException(404, "No such answer.")
                target["feedback"] = changes.get("feedback")
            for field in ("title", "pinned"):
                if changes.get(field) is not None:
                    record[field] = changes[field]
            self._save(key, record)

    def delete_owner(self, owner):
        """Remove one account from active storage and fence late writes by its old requests."""
        if not re.fullmatch(r"[0-9a-f]{64}", owner):
            raise ValueError("Invalid owner")
        with self.lock:
            directory = self.root / owner
            if directory.is_symlink():
                raise OSError("Unexpected data path")
            try:
                files = list(directory.iterdir())
            except FileNotFoundError:
                files = []
            # Never follow paths supplied by a client or recurse outside this namespace.
            for path in files:
                if not re.fullmatch(r"[0-9a-f]{64}\.(?:rf|tmp)", path.name):
                    raise OSError("Unexpected data file")
            for path in files:
                path.unlink(missing_ok=True)
            for key in list(self.chats):
                if key.startswith(owner + "_"):
                    self.chats.pop(key)
            self.revoked.add(owner)
            try:
                directory.rmdir()
            except OSError:
                # Mounted object stores may not implement empty directory removal.
                pass

    def drop_chat(self, key):
        with self.lock:
            self._path(key).unlink(missing_ok=True)
            self.chats.pop(key, None)

    def _index(self, key, record):
        store = ChatStore(record)
        self.chats[key] = store
        self.chats.move_to_end(key)
        if len(self.chats) > 12:
            self.chats.popitem(last=False)
        return store

    def add_documents(self, key, chat_id, files):
        with self.lock:
            record = self._read(key) or _new(chat_id, Path(files[0][1]).stem)
            out = []
            for path, name, size in files:
                try:
                    chunks = load_and_chunk_pdf(path)
                except Exception:
                    chunks = []
                if not chunks or len(chunks) + len(record["chunks"]) > 1500:
                    message = ("This chat exceeds 1,500 chunks." if chunks else
                               "Cannot extract text. Check the PDF or run OCR first.")
                    out.append(dict(file_name=name, status="error", message=message))
                    continue
                doc_id = uuid.uuid4().hex
                pages = set()
                for i, chunk in enumerate(chunks):
                    page = chunk.metadata.get("page", 0)
                    pages.add(page)
                    metadata = dict(doc_id=doc_id, file_name=name, source=name, page=page,
                                    page_number=page + 1, chunk_id=f"{doc_id}:{i}",
                                    char_count=len(chunk.page_content))
                    record["chunks"].append(dict(page_content=chunk.page_content, metadata=metadata))
                meta = dict(doc_id=doc_id, name=name, file_name=name, size=size, pages=len(pages),
                            chunks=len(chunks), status="ready")
                record["documents"].append(meta)
                out.append(meta)
            if any(m["status"] == "ready" for m in out):
                self.chats.pop(key, None)
                self._save(key, record)
            return out

    def remove_document(self, key, doc_id=None, name=None):
        with self.lock:
            record = self._read(key)
            if not record:
                return 0
            docs = record["documents"]
            doc = next((d for d in docs if d["doc_id"] == doc_id or d["name"] == name), None)
            if doc:
                docs.remove(doc)
                record["chunks"] = [c for c in record["chunks"] if c["metadata"]["doc_id"] != doc["doc_id"]]
                self.chats.pop(key, None)
                if docs or record["messages"]:
                    self._save(key, record)
                else:
                    self.drop_chat(key)
            return len(docs)

    def begin(self, key, chat_id, question, regenerate_id=None):
        with self.lock:
            record = self._read(key) or _new(chat_id, question[:48])
            messages = record["messages"]
            if regenerate_id:
                index = next((i for i, m in enumerate(messages) if m["id"] == regenerate_id
                              and m["role"] == "assistant"), -1)
                if index < 1 or messages[index - 1]["content"] != question:
                    raise HTTPException(409, "Reload this chat before retrying.")
                previous = messages[:index - 1]
                answer_id = regenerate_id
            else:
                previous = messages[:]
                answer_id = uuid.uuid4().hex
                messages.extend([
                    dict(role="user", id=uuid.uuid4().hex, content=question, ts=_now()),
                    dict(role="assistant", id=answer_id, content="Answer interrupted. Try again."),
                ])
                self._save(key, record)
            history = [dict(question=q["content"], answer=a["content"], is_fallback=a.get("is_fallback"))
                       for q, a in zip(previous[::2], previous[1::2]) if a.get("route")]
            store = self.chats.get(key) or self._index(key, record)
            return store, history, answer_id

    def finish(self, key, answer_id, content, result):
        with self.lock:
            record = self._read(key)
            if not record:
                return  # Never recreate a deleted chat after an in-flight answer.
            for message in record["messages"]:
                if message["id"] == answer_id:
                    # Source excerpts already exist under sources. Do not persist a second copy.
                    if "debug" in result:
                        result = {**result, "debug": {k: v for k, v in result["debug"].items()
                                                    if k not in {"chunks", "normalized_question"}}}
                    message.update(result, content=content, ts=_now(), feedback=None)
                    self._save(key, record)
                    return

    def reset(self, key):
        with self.lock:
            record = self._read(key)
            if record:
                record["messages"] = []
                if record["documents"]:
                    self._save(key, record)
                else:
                    self.drop_chat(key)


def open_state():
    root = Path(os.getenv("RAGFORGE_DATA_DIR", ".ragforge/accounts"))
    secret = os.getenv("RAGFORGE_DATA_KEY")
    if os.getenv("SPACE_ID"):
        if not secret or not root.is_dir() or not os.path.ismount(root):
            raise RuntimeError("Private data volume or RAGFORGE_DATA_KEY is missing.")
    if not secret:
        root.mkdir(parents=True, exist_ok=True)
        path = root / "local.key"
        if not path.exists():
            with path.open("xb") as file:
                file.write(Fernet.generate_key())
        secret = path.read_bytes()
    return AppState(root, secret)
