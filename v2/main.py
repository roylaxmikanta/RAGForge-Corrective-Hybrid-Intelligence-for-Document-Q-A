"""RAGForge v2 — FastAPI server (diagram-driven).

Endpoints:
    GET    /                                  -> web UI
    GET    /api/status                        -> status
    POST   /chats/{chat_id}/documents         -> ingest PDFs (multipart, multiple)
    DELETE /chats/{chat_id}/documents/{doc_id}-> remove one document
    DELETE /chats/{chat_id}                    -> delete chat + its index folder
    POST   /chats/{chat_id}/ask                -> SSE answer stream
    POST   /api/reset                          -> clear history (legacy)
Legacy aliases kept so older clients keep working:
    POST /api/upload, /api/chat, /api/delete_chat, /api/delete_document
"""

import os
import json
import logging
import tempfile

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from v2.state import state
from v2.pipeline import run_chat

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ragforge.v2")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
app = FastAPI(title="RAGForge v2", version="2.2.0")


class AskRequest(BaseModel):
    question: str
    history: list = []
    regenerate: bool = False


class ChatRequest(BaseModel):
    session_id: str = "default"
    message: str = ""


class DeleteDocRequest(BaseModel):
    session_id: str
    name: str = ""


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _ask_stream(chat_id, question, history):
    store = state.get_chat(chat_id)
    for ev in run_chat(chat_id, question, store, history):
        yield _sse(ev)


# ---------- UI / status ----------
@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/status")
def get_status():
    return {"documents_loaded": state.has_any_documents(),
            "active_sessions": len(state.sessions),
            "model": os.environ.get("GROQ_LLM_MODEL", "openai/gpt-oss-20b")}


# ---------- Part B: ingestion ----------
@app.post("/chats/{chat_id}/documents")
async def add_documents(chat_id: str, files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")
    tmp_paths = []
    payload = []
    try:
        for f in files:
            name = f.filename or "upload.pdf"
            if not name.lower().endswith(".pdf"):
                payload.append({"file_name": name, "status": "error",
                                "message": "Only PDF files are supported."})
                continue
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
            tmp.write(await f.read())
            tmp.close()
            tmp_paths.append(tmp.name)
            payload.append((tmp.name, name, getattr(f, "size", 0) or 0))
        metas = await run_in_threadpool(state.add_documents, chat_id, payload)
        return {"chat_id": chat_id, "documents": metas}
    finally:
        for p in tmp_paths:
            try:
                os.remove(p)
            except OSError:
                pass


@app.delete("/chats/{chat_id}/documents/{doc_id}")
def delete_document(chat_id: str, doc_id: str):
    remaining = state.remove_document(chat_id, doc_id)
    return {"ok": True, "remaining": remaining}


@app.delete("/chats/{chat_id}")
def delete_chat(chat_id: str):
    state.drop_chat(chat_id)
    return {"ok": True}


# ---------- Part C: ask ----------
@app.post("/chats/{chat_id}/ask")
def ask(chat_id: str, req: AskRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question must not be empty.")
    history = req.history if isinstance(req.history, list) else []
    return StreamingResponse(
        _ask_stream(chat_id, req.question, history),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------- Legacy aliases ----------
@app.post("/api/upload")
async def legacy_upload(chat_id: str = "default", files: list[UploadFile] = File(...)):
    return await add_documents(chat_id, files)


@app.post("/api/chat")
def legacy_chat(req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message must not be empty.")
    history = state.history(req.session_id)
    return StreamingResponse(_ask_stream(req.session_id, req.message, history),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/delete_chat")
def legacy_delete_chat(req: ChatRequest):
    state.drop_chat(req.session_id)
    return {"ok": True}


@app.post("/api/delete_document")
def legacy_delete_document(req: DeleteDocRequest):
    store = state.get_chat(req.session_id)
    doc = next((d for d in store.documents if d.get("name") == req.name), None)
    if doc:
        state.remove_document(req.session_id, doc.get("doc_id"))
    return {"ok": True}


@app.post("/api/reset")
def reset(req: ChatRequest):
    state.sessions.pop(req.session_id, None)
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _main():
    import uvicorn
    uvicorn.run("v2.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    _main()