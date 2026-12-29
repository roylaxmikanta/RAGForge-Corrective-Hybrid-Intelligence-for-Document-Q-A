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
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse, HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from v2.accounts import Accounts
from v2.policies import policies, page_head, copyright_line
from v2.hosting import auth, chat_key, protect
from v2.state import open_state
from v2.voice import voice
from v2.pipeline import run_chat
from config import GROQ_LLM_MODEL
from rag.llm import LOCAL_MODEL
from typing import Literal

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("ragforge.v2")
state = open_state()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
app = FastAPI(title="RAGForge v2", version="2.3.0", debug=False,
              openapi_url=None, redirect_slashes=False)
app.state.accounts = Accounts(state)
app.middleware("http")(protect)
app.include_router(auth)
app.include_router(policies)
app.include_router(voice)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # FastAPI's default validation detail can echo the rejected input.
    if request.url.path.startswith("/auth/"):
        return JSONResponse({"detail": "Check your email, password and CAPTCHA."}, 422)
    return await request_validation_exception_handler(request, exc)


class Changes(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=255)
    pinned: bool | None = None
    message_id: str | None = Field(None, max_length=64)
    feedback: Literal["up", "down"] | None = None


class AskRequest(BaseModel):
    question: str = Field(max_length=8192)
    language: str | None = Field(None, pattern=r"^[a-z]{2}$")
    regenerate_id: str | None = Field(None, max_length=64)


class ChatRequest(BaseModel):
    session_id: str = "default"
    message: str = Field(default="", max_length=8192)


class DeleteDocRequest(BaseModel):
    session_id: str
    name: str = ""


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _ask_stream(key, chat_id, question, store, history, answer_id, language):
    parts = []
    for ev in run_chat(chat_id, question, store, history, language):
        if ev["type"] == "token":
            parts.append(ev["content"])
        elif ev["type"] == "result":
            state.finish(key, answer_id, "".join(parts), {k: v for k, v in ev.items() if k != "type"})
            ev["id"] = answer_id
        elif ev["type"] == "error":
            state.finish(key, answer_id, ev["message"], {})
            ev["id"] = answer_id
        yield _sse(ev)


# ---------- UI / status ----------
def _screen(user, mobile=False, erase=False):
    name = "index.html" if user and not erase else "login.html"
    html = (Path(STATIC_DIR) / name).read_text(encoding="utf-8")
    title = "PDF workspace" if user else "Sign in or create an account"
    description = "Upload PDFs, ask questions by voice or text and check cited passages in your saved chats."
    if mobile:
        title = "Mobile PDF workspace" if user else "RAGForge Mobile sign-in"
        description = "Install RAGForge on your phone to ask PDF questions by voice and hear answers with page references."
        head = (Path(STATIC_DIR) / "mobile-head.html").read_text(encoding="utf-8")
        html = html.replace("</head>", head + "</head>").replace('href="/" class="brand"', 'href="/mobile" class="brand"')
    elif erase:
        title = "Delete account and data"
        description = "Use your RAGForge password or recovery code to delete your account, uploaded documents and conversations."
    return HTMLResponse(html.replace("<!-- page metadata -->", page_head(title, description))
                        .replace("<!-- copyright -->", copyright_line()))


@app.get("/")
def index(request: Request):
    return _screen(request.state.user)


@app.get("/delete-account")
def delete_account_page():
    return _screen(None, erase=True)


@app.get("/mobile")
def mobile(request: Request):
    return _screen(request.state.user, mobile=True)


@app.get("/favicon.ico")
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "icon-192.png"), media_type="image/png")


@app.get("/mobile-sw.js")
def mobile_worker():
    return FileResponse(Path(STATIC_DIR) / "mobile-sw.js", media_type="text/javascript")


@app.get("/healthz")
def health():
    return {"app": "RAGForge", "login_required": True}


@app.get("/api/history")
def history(request: Request):
    user = request.state.user
    return {"chats": state.history(user.owner), "email": user.email, "csrf": user.csrf,
            "model": LOCAL_MODEL or GROQ_LLM_MODEL}


@app.patch("/chats/{chat_id}")
def update(request: Request, chat_id: str, req: Changes):
    state.update(chat_key(request, chat_id), req.model_dump(exclude_unset=True))
    return {"ok": True}


@app.get("/api/status")
def get_status(request: Request):
    chats = state.history(request.state.user.owner)
    return {"app": "RAGForge", "documents_loaded": any(c["documents"] for c in chats),
            "active_sessions": sum(bool(c["messages"]) for c in chats),
            "isolated": True, "model": LOCAL_MODEL or GROQ_LLM_MODEL}


# ---------- Part B: ingestion ----------
@app.post("/chats/{chat_id}/documents")
async def add_documents(request: Request, chat_id: str, files: list[UploadFile] = File(...)):
    key = chat_key(request, chat_id)
    if not 1 <= len(files) <= 10:
        raise HTTPException(status_code=400, detail="Upload between 1 and 10 PDFs.")
    tmp_paths = []
    payload = []
    try:
        for f in files:
            name = os.path.basename((f.filename or "upload.pdf").replace("\\", "/"))[:255]
            content = await f.read()
            if not name.lower().endswith(".pdf") or b"%PDF-" not in content[:1024]:
                payload.append({"file_name": name, "status": "error",
                                "message": "Only PDF files are supported."})
                continue
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                tmp_paths.append(tmp.name)
                tmp.write(content)
            payload.append((tmp.name, name, getattr(f, "size", 0) or 0))
        valid = [item for item in payload if isinstance(item, tuple)]
        metas = iter(await run_in_threadpool(state.add_documents, key, chat_id, valid) if valid else [])
        return {"chat_id": chat_id, "documents": [
            next(metas) if isinstance(item, tuple) else item for item in payload
        ]}
    finally:
        for p in tmp_paths:
            try:
                os.remove(p)
            except OSError:
                pass


@app.delete("/chats/{chat_id}/documents/{doc_id}")
def delete_document(request: Request, chat_id: str, doc_id: str):
    remaining = state.remove_document(chat_key(request, chat_id), doc_id)
    return {"ok": True, "remaining": remaining}


@app.delete("/chats/{chat_id}")
def delete_chat(request: Request, chat_id: str):
    state.drop_chat(chat_key(request, chat_id))
    return {"ok": True}


# ---------- Part C: ask ----------
@app.post("/chats/{chat_id}/ask")
def ask(request: Request, chat_id: str, req: AskRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question must not be empty.")
    key = chat_key(request, chat_id)
    snapshot = state.begin(key, chat_id, req.question, req.regenerate_id)
    return StreamingResponse(
        _ask_stream(key, chat_id, req.question, *snapshot, req.language),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------- Legacy aliases ----------
@app.post("/api/upload")
async def legacy_upload(request: Request, chat_id: str = "default", files: list[UploadFile] = File(...)):
    return await add_documents(request, chat_id, files)


@app.post("/api/chat")
def legacy_chat(request: Request, req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message must not be empty.")
    return ask(request, req.session_id, AskRequest(question=req.message))


@app.post("/api/delete_chat")
def legacy_delete_chat(request: Request, req: ChatRequest):
    state.drop_chat(chat_key(request, req.session_id))
    return {"ok": True}


@app.post("/api/delete_document")
def legacy_delete_document(request: Request, req: DeleteDocRequest):
    key = chat_key(request, req.session_id)
    state.remove_document(key, name=req.name)
    return {"ok": True}


@app.post("/api/reset")
def reset(request: Request, req: ChatRequest):
    state.reset(chat_key(request, req.session_id))
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _main():
    import uvicorn
    uvicorn.run("v2.main:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    _main()
