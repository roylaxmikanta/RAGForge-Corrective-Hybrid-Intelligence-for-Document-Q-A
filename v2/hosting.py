"""Single-worker password sessions and request boundaries for RAGForge."""
import asyncio
import os
import re
import secrets
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Literal

from captcha.image import ImageCaptcha
from captcha.audio import AudioCaptcha
from v2.accounts import Credentials, digest, normalize
from v2.policies import policy_response
from starlette.concurrency import run_in_threadpool
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request
from starlette.responses import JSONResponse, Response

load_dotenv()
auth = APIRouter()
_account_lock = asyncio.Lock()
SESSION_SECONDS = 8 * 3600
PUBLIC_HOST = os.getenv("SPACE_HOST") or os.getenv("RAGFORGE_HOST", "")
_sessions = OrderedDict()
_pending = OrderedDict()
_requests = OrderedDict()


@dataclass(frozen=True)
class Identity:
    owner: str
    email: str
    csrf: str


def _remember(cache, key, value, lifetime):
    now = time.monotonic()
    while cache and (len(cache) >= 4096 or next(iter(cache.values()))[0] <= now):
        cache.popitem(last=False)
    cache[key] = (now + lifetime, value)


def _throttled(owner, action, limit):
    now = time.monotonic()
    key = owner, action
    recent = _requests.pop(key, deque())
    while recent and recent[0] < now - 60:
        recent.popleft()
    _requests[key] = recent
    if len(_requests) > 8192:
        _requests.popitem(last=False)
    if len(recent) >= limit:
        return True
    recent.append(now)
    return False


def chat_key(request: Request, chat_id: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", chat_id):
        raise HTTPException(400, "Invalid chat identifier.")
    return request.state.user.owner + "_" + digest(chat_id)


def _cookie(request, response, name, value, ttl):
    response.set_cookie(request.state.prefix + name, value, max_age=ttl, httponly=True,
                        secure=bool(request.state.prefix), samesite="lax", path="/")


@auth.post("/auth/logout")
async def logout(request: Request):
    _sessions.pop(request.state.session_key, None)
    response = JSONResponse({"ok": True})
    _cookie(request, response, "ragforge", "", 0)
    _cookie(request, response, "rf_check", "", 0)
    return response


def _captcha_code():
    # The audio and image present the very same single-use challenge.
    return f"{secrets.randbelow(1000000):06d}"


def _picture(code):
    return ImageCaptcha(width=222, height=76, font_sizes=(38, 42, 46)).generate(code).getvalue()


def _client(request):
    # Rate limits supplement the one-use challenge and per-account throttling.
    peer = request.client.host if request.client else "local"
    if PUBLIC_HOST:
        peer = request.headers.get("x-forwarded-for", peer).split(",")[-1].strip()
    return digest(peer)


@auth.get("/auth/captcha")
async def challenge(request: Request):
    if _throttled(_client(request), "captcha", 80) or _throttled("all", "images", 240):
        raise HTTPException(429, "Too many requests. Try again in a minute.")
    token = secrets.token_urlsafe()
    code = _captcha_code()
    png = await run_in_threadpool(_picture, code)
    _remember(_pending, digest(token), code, 300)
    result = Response(png, media_type="image/png")
    _cookie(request, result, "rf_check", token, 300)
    return result


@auth.get("/auth/audio")
async def audio_challenge(request: Request):
    token = request.cookies.get(request.state.prefix + "rf_check", "")
    expires, code = _pending.get(digest(token), (0, ""))
    if not code or expires <= time.monotonic():
        raise HTTPException(400, "Refresh the challenge.")
    if _throttled(_client(request), "audio", 16) or _throttled("all", "audio", 60):
        raise HTTPException(429, "Please wait a minute.")
    data = await run_in_threadpool(AudioCaptcha().generate, code)
    return Response(bytes(data), media_type="audio/wav")


@auth.post("/auth/{action}")
async def authenticate(request: Request, action: Literal["login", "register", "recover", "erase"], form: Credentials):
    token = request.cookies.get(request.state.prefix + "rf_check", "")
    expires, code = _pending.pop(digest(token), (0, ""))
    supplied = form.captcha.strip().upper()
    if (_throttled(_client(request), "auth", 50) or
            _throttled("all", "attempts", 180)):
        raise HTTPException(429, "Too many requests. Try again in a minute.")
    if (not code or expires <= time.monotonic() or not supplied.isascii()
            or not secrets.compare_digest(supplied, code)):
        raise HTTPException(400, "Incorrect or expired CAPTCHA. Try the new image.")
    email = normalize(form.email)
    if _throttled(digest(email), "password", 8):
        raise HTTPException(429, "Too many attempts. Try again in a minute.")
    async with _account_lock:
        owner, recovery = await run_in_threadpool(
            request.app.state.accounts.authenticate, action, email, form)
        if action in {"recover", "erase"}:
            for k, (_, user) in list(_sessions.items()):
                if user.owner == owner:
                    _sessions.pop(k, None)
        if action == "erase":
            result = JSONResponse({"ok": True})
            if request.state.user and request.state.user.owner == owner:
                _cookie(request, result, "ragforge", "", 0)
            _cookie(request, result, "rf_check", "", 0)
            return result
        _sessions.pop(request.state.session_key, None)
        sid = secrets.token_urlsafe()
        user = Identity(owner, email, secrets.token_urlsafe())
        _remember(_sessions, digest(sid), user, SESSION_SECONDS)
    response = JSONResponse({"ok": True, "recovery": recovery})
    _cookie(request, response, "rf_check", "", 0)
    _cookie(request, response, "ragforge", sid, SESSION_SECONDS)
    return response


@auth.get("/api/me")
async def me(request: Request):
    user = request.state.user
    return {"email": user.email, "csrf": user.csrf}


async def protect(request: Request, call_next):
    host = request.headers.get("host", "")
    path = request.scope["path"]
    if path == "/engine" or path.startswith("/engine/"):
        return JSONResponse({"detail": "Not found."}, 404)
    local = re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::\d+)?", host)
    forwarded = any(h in request.headers for h in ("x-forwarded-host", "x-forwarded-for", "x-forwarded-proto"))
    if not ((local and not forwarded) or (PUBLIC_HOST and host == PUBLIC_HOST)):
        return JSONResponse({"detail": "Invalid host."}, 400)
    request.state.origin = ("http://" if local else "https://") + host
    request.state.prefix = "" if local else "__Host-"
    key = digest(request.cookies.get(request.state.prefix + "ragforge", ""))
    request.state.session_key = key
    deadline, user = _sessions.get(key, (0, None))
    if deadline <= time.monotonic():
        _sessions.pop(key, None)
        user = None
    request.state.user = user
    signing_in = path in {"/auth/login", "/auth/register", "/auth/recover", "/auth/erase"}
    public = signing_in or path in {"/", "/favicon.ico", "/healthz", "/auth/captcha", "/auth/audio", "/static/styles.css",
                  "/privacy", "/terms", "/refunds", "/cookies", "/about", "/delete-account", "/licenses",
                  "/static/preferences.js", "/static/policies.css",
                  "/static/login.js", "/mobile", "/mobile-sw.js", "/static/mobile.js",
                  "/static/mobile.css", "/static/mobile.webmanifest", "/static/icon-192.png",
                  "/static/icon-512.png"}
    site_path = request.method in {"GET", "HEAD"} and not path.startswith(("/api/", "/auth/", "/static/", "/chats/"))
    if not user and not public and not site_path:
        return JSONResponse({"detail": "Sign in first."}, 401, headers={"Cache-Control": "no-store"})

    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin", "" if signing_in else request.state.origin)
        if origin != request.state.origin or request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
            return JSONResponse({"detail": "Invalid origin."}, 403)
        if signing_in:
            if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
                return JSONResponse({"detail": "Expected JSON."}, 415)
        elif not user or not secrets.compare_digest(request.headers.get("x-csrf-token", "").encode(), user.csrf.encode()):
            return JSONResponse({"detail": "Invalid session."}, 403)
        size = request.headers.get("content-length", "" if signing_in else "0")
        upload = path.endswith(("/documents", "/upload"))
        limit = 25 * 1024 * 1024 if upload else 256 * 1024
        if signing_in:
            limit = 4096
        if path == "/api/voice/transcribe":
            limit = 3 * 1024 * 1024
            upload = True
        if ("transfer-encoding" in request.headers or not re.fullmatch(r"[0-9]{1,9}", size)
                or int(size) > limit):
            return JSONResponse({"detail": "Request too large or missing fixed length."}, 413)
        if not signing_in and path != "/auth/logout" and _throttled(user.owner, upload, 6 if upload else 30):
            return JSONResponse({"detail": "Try again in one minute."}, 429)
    if not public and not user and site_path:
        response = policy_response("404")
    else:
        response = await call_next(request)
        if site_path and response.status_code == 404:
            response = policy_response("404")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    return response
