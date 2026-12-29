"""One-worker OAuth sessions and request boundaries for RAGForge."""
import base64
import hashlib
import os
import re
import secrets
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request
from starlette.responses import JSONResponse, RedirectResponse

load_dotenv()
auth = APIRouter()
PROVIDER = "https://huggingface.co/oauth"
SESSION_SECONDS = 8 * 3600
PUBLIC_HOST = os.getenv("SPACE_HOST") or os.getenv("RAGFORGE_HOST", "")
CLIENT = os.getenv("OAUTH_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("OAUTH_CLIENT_SECRET", "")
_sessions = OrderedDict()
_pending = OrderedDict()
_requests = OrderedDict()


@dataclass(frozen=True)
class Identity:
    owner: str
    email: str
    csrf: str


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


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
    return request.state.user.owner + "_" + _digest(chat_id)


def _cookie(request, response, name, value, ttl):
    response.set_cookie(request.state.prefix + name, value, max_age=ttl, httponly=True,
                        secure=bool(request.state.prefix), samesite="lax", path="/")


@auth.get("/auth/login")
async def login(request: Request, mobile: bool = False):
    if not CLIENT:
        raise HTTPException(503, "Configure Hugging Face OAuth before signing in.")
    state = secrets.token_urlsafe()
    binding = secrets.token_urlsafe()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    callback = request.state.origin + "/auth/callback"
    _remember(_pending, _digest(state + "." + binding), (verifier, callback, "/mobile" if mobile else "/"), 600)
    query = urlencode(dict(client_id=CLIENT, redirect_uri=callback, response_type="code",
                           scope="openid profile email", state=state,
                           code_challenge=challenge.decode(), code_challenge_method="S256"))
    response = RedirectResponse(PROVIDER + "/authorize?" + query, 303)
    _cookie(request, response, "rf_login", binding, 600)
    return response


async def _userinfo(code, verifier, callback):
    credentials = (CLIENT, CLIENT_SECRET) if CLIENT_SECRET else None
    async with httpx.AsyncClient(timeout=15) as client:
        result = await client.post(PROVIDER + "/token", auth=credentials, data={
            "client_id": CLIENT, "code": code, "code_verifier": verifier,
            "redirect_uri": callback, "grant_type": "authorization_code",
        })
        token = result.raise_for_status().json()["access_token"]
        result = await client.get(PROVIDER + "/userinfo", headers={"Authorization": "Bearer " + token})
        return result.raise_for_status().json()


@auth.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    binding = request.cookies.get(request.state.prefix + "rf_login", "")
    deadline, flow = _pending.pop(_digest(state + "." + binding), (0, None))
    home = flow[2] if flow else "/"
    failure = RedirectResponse(home + "?login=failed", 303)
    _cookie(request, failure, "rf_login", "", 0)
    if not code or deadline <= time.monotonic() or flow[1] != request.state.origin + "/auth/callback":
        return failure
    try:
        info = await _userinfo(code, *flow[:2])
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return failure
    if not info.get("sub") or not info.get("email") or info.get("email_verified") is not True:
        failure.headers["location"] = home + "?login=verify"
        return failure
    # Bind to the immutable account ID. Email can change or be recycled.
    user = Identity(_digest("hf:" + info["sub"]), info["email"], secrets.token_urlsafe())
    _sessions.pop(request.state.session_key, None)
    sid = secrets.token_urlsafe()
    _remember(_sessions, _digest(sid), user, SESSION_SECONDS)
    response = RedirectResponse(home, 303)
    _cookie(request, response, "rf_login", "", 0)
    _cookie(request, response, "ragforge", sid, SESSION_SECONDS)
    return response


@auth.post("/auth/logout")
async def logout(request: Request):
    _sessions.pop(request.state.session_key, None)
    response = JSONResponse({"ok": True})
    _cookie(request, response, "ragforge", "", 0)
    _cookie(request, response, "rf_login", "", 0)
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
    key = _digest(request.cookies.get(request.state.prefix + "ragforge", ""))
    request.state.session_key = key
    deadline, user = _sessions.get(key, (0, None))
    if deadline <= time.monotonic():
        _sessions.pop(key, None)
        user = None
    request.state.user = user
    public = path in {"/", "/healthz", "/auth/login", "/auth/callback",
                      "/static/styles.css", "/static/login.js", "/mobile", "/mobile-sw.js",
                      "/static/mobile.js", "/static/mobile.css", "/static/mobile.webmanifest",
                      "/static/icon-192.png", "/static/icon-512.png"}
    if not user and not public:
        return JSONResponse({"detail": "Sign in first."}, 401, headers={"Cache-Control": "no-store"})

    if request.method not in ("GET", "HEAD"):
        if (not user or request.headers.get("origin", request.state.origin) != request.state.origin
                or request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
                or not secrets.compare_digest(request.headers.get("x-csrf-token", "").encode(), user.csrf.encode())):
            return JSONResponse({"detail": "Invalid session or origin."}, 403)
        size = request.headers.get("content-length", "0")
        upload = path.endswith(("/documents", "/upload"))
        limit = 25 * 1024 * 1024 if upload else 256 * 1024
        if path == "/api/voice/transcribe":
            limit = 3 * 1024 * 1024
            upload = True
        if ("transfer-encoding" in request.headers or not re.fullmatch(r"[0-9]{1,9}", size)
                or int(size) > limit):
            return JSONResponse({"detail": "Request too large or missing fixed length."}, 413)
        if path != "/auth/logout" and _throttled(user.owner, upload, 6 if upload else 30):
            return JSONResponse({"detail": "Try again in one minute."}, 429)
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    return response
