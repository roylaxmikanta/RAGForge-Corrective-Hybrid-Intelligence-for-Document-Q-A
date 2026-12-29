"""Run with python -m unittest discover -s tests. No remote accounts required."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from collections import OrderedDict
import httpx
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from sample_pdf import pdf
from v2 import hosting, main
from v2.state import AppState

HOST = "demo.hf.space"
BASE = "https://" + HOST


def answer(chat_id, question, store, history, language=None):
    yield {"type": "token", "content": "One answer"}
    yield {"type": "result", "route": "documents", "sources": []}
    yield {"type": "done"}


class Accounts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.key = Fernet.generate_key()
        for item in [
            patch.multiple(hosting, PUBLIC_HOST=HOST, CLIENT="demo", _requests=OrderedDict(), _userinfo=AsyncMock()),
            patch.multiple(main, state=AppState(self.root, self.key), run_chat=answer),
            patch("v2.state.get_embeddings", return_value=None),
            patch("v2.state.FAISS.from_documents"),
        ]:
            item.start()
            self.addCleanup(item.stop)
        self.a, self.b = (TestClient(main.app, base_url=BASE) for _ in range(2))
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)

    def authorize(self, client):
        res = client.get("/auth/login", follow_redirects=False)
        url = urlsplit(res.headers["location"])
        query = parse_qs(url.query)
        self.assertEqual(url.hostname, "huggingface.co")
        self.assertEqual(query["redirect_uri"], [BASE + "/auth/callback"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        return "/auth/callback?code=abc&state=" + query["state"][0]

    def login(self, client, sub="A"):
        hosting._userinfo.return_value = dict(sub=sub, email=sub + "@example.org", email_verified=True)
        result = client.get(self.authorize(client), follow_redirects=False)
        self.assertEqual(result.headers["location"], "/")
        cookie = result.headers["set-cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=lax", "__Host-ragforge"):
            self.assertIn(flag, cookie)
        me = client.get("/api/me").json()
        self.assertEqual(me["email"], sub + "@example.org")
        client.headers["X-CSRF-Token"] = me["csrf"]

    def test_anonymous_blocked_including_aliases(self):
        self.assertIn('id="signIn"', self.a.get("/").text)
        for url in ["/api/me", "/api/status", "/api/history", "/static/index.html", "/static/app.js"]:
            self.assertEqual(self.a.get(url).status_code, 401)
        for url in ["/api/upload", "/api/chat", "/api/delete_chat", "/api/delete_document",
                    "/api/reset", "/chats/X/ask", "/chats/X/documents"]:
            self.assertEqual(self.a.post(url).status_code, 401)
        self.assertEqual(self.a.delete("/chats/X").status_code, 401)
        self.assertEqual(self.a.get("/", headers={"host": "evil.invalid"}).status_code, 400)

    def test_state_binding_one_use_and_verified_email(self):
        url = self.authorize(self.a)
        self.b.get(url)
        hosting._userinfo.assert_not_awaited()
        hosting._userinfo.return_value = dict(sub="A", email="a@example.org", email_verified=False)
        self.assertEqual(self.a.get(url).url.query, b"login=verify")
        self.a.get(url)
        hosting._userinfo.assert_awaited_once()
        self.assertEqual(self.a.get("/api/history").status_code, 401)

    def test_origin_token_logout_and_expiry(self):
        self.login(self.a)
        self.assertEqual(self.a.post("/api/reset", json={}, headers={"origin": "https://evil.invalid"}).status_code, 403)
        self.assertEqual(self.a.post("/api/reset", json={}, headers={"x-csrf-token": ""}).status_code, 403)
        self.assertEqual(self.a.post("/api/delete_chat", json={"session_id": ".."}).status_code, 400)
        self.assertEqual(self.a.post("/api/upload", headers={"content-length": "30000000"}).status_code, 413)
        self.b.cookies.update(self.a.cookies)
        self.a.post("/auth/logout").raise_for_status()
        self.assertEqual(self.b.get("/api/me").status_code, 401)
        self.login(self.a)
        with patch("v2.hosting.time.monotonic", return_value=10**12):
            self.assertEqual(self.a.get("/api/me").status_code, 401)

    def test_persistence_and_account_isolation(self):
        self.login(self.a)
        self.login(self.b, "B")
        self.a.post("/chats/same/documents", files={"files": ("demo.pdf", pdf("Secret harbor"))}).raise_for_status()
        result = self.a.post("/chats/same/ask", json={"question": "My private question"}).raise_for_status()
        self.assertIn("One answer", result.text)
        self.a.patch("/chats/same", json={"title": "My title", "pinned": True}).raise_for_status()
        self.assertFalse(self.b.get("/api/history").json()["chats"])
        self.b.delete("/chats/same").raise_for_status()
        self.b.post("/api/chat", json={"session_id": "same", "message": "B only"}).raise_for_status()
        self.assertNotIn("My private question", self.b.get("/api/history").text)
        for path in self.root.rglob("*.rf"):
            self.assertNotIn(b"private question", path.read_bytes())
            self.assertNotIn(b"Secret harbor", path.read_bytes())
        main.state = AppState(self.root, self.key)
        self.a.post("/auth/logout").raise_for_status()
        self.login(self.b, "A")
        record, = self.b.get("/api/history").json()["chats"]
        self.assertEqual(record["title"], "My title")
        self.assertTrue(record["pinned"])
        self.assertNotIn("chunks", record)
        self.assertEqual(record["documents"][0]["name"], "demo.pdf")
        self.assertEqual([m["content"] for m in record["messages"]], ["My private question", "One answer"])
        self.b.post("/chats/same/ask", json={"question": "My private question",
                    "regenerate_id": record["messages"][1]["id"]}).raise_for_status()
        self.assertEqual(len(self.b.get("/api/history").json()["chats"][0]["messages"]), 2)
        self.b.delete("/chats/same").raise_for_status()
        self.assertEqual(self.b.get("/api/history").json()["chats"], [])

    def test_storage_probe_and_rate_limits(self):
        main.state.check_storage()
        self.assertEqual(list(self.root.rglob("*.rf")), [])
        self.login(self.a, "limited")
        for _ in range(30):
            self.a.post("/api/reset", json={}).raise_for_status()
        self.assertEqual(self.a.post("/api/reset", json={}).status_code, 429)
        self.a.post("/auth/logout").raise_for_status()

    def test_tampered_record_fails_closed(self):
        self.login(self.a)
        self.a.post("/api/chat", json={"message": "Question"}).raise_for_status()
        next(self.root.rglob("*.rf")).write_bytes(b"not a record")
        self.assertEqual(self.a.get("/api/history").status_code, 503)


class ProviderExchange(unittest.IsolatedAsyncioTestCase):
    async def test_server_side_code_exchange(self):
        seen = []

        def respond(request):
            seen.append(request.url.path)
            self.assertEqual(request.url.host, "huggingface.co")
            if request.url.path == "/oauth/token":
                fields = parse_qs(request.content.decode())
                self.assertEqual(fields["code_verifier"], ["verifier"])
                self.assertEqual(fields["redirect_uri"], [BASE + "/auth/callback"])
                return httpx.Response(200, json={"access_token": "temporary"})
            self.assertEqual(request.headers["authorization"], "Bearer temporary")
            return httpx.Response(200, json={"sub": "subject", "email_verified": True})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch.object(hosting.httpx, "AsyncClient", return_value=client):
            info = await hosting._userinfo("code", "verifier", BASE + "/auth/callback")
        self.assertEqual(info["sub"], "subject")
        self.assertEqual(seen, ["/oauth/token", "/oauth/userinfo"])
