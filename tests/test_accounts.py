"""Run with python -m unittest discover -s tests. No remote accounts required."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from collections import OrderedDict
from v2.accounts import Accounts as PasswordAccounts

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
        db = AppState(self.root, self.key)
        for item in [
            patch.multiple(hosting, PUBLIC_HOST=HOST, _requests=OrderedDict(), _captcha_code=lambda:"452813"),
            patch.multiple(main, state=db, run_chat=answer),
            patch.object(main.app.state, "accounts", PasswordAccounts(db)),
            patch("v2.state.get_embeddings", return_value=None),
            patch("v2.state.FAISS.from_documents"),
        ]:
            item.start()
            self.addCleanup(item.stop)
        self.a, self.b = (TestClient(main.app, base_url=BASE) for _ in range(2))
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)

    def submit(self, client, action="register", sub="A", **fields):
        pic = client.get("/auth/captcha")
        self.assertEqual(pic.headers["content-type"], "image/png")
        self.assertTrue(pic.content.startswith(b"\x89PNG"))
        data = {"email": sub + "@example.org", "password": "Only local account fixtures!",
                "captcha": "452813", "adult":True, "terms":True, "processing":True, **fields}
        return client.post("/auth/" + action, headers={"origin": BASE}, json=data)

    def login(self, client, sub="A"):
        result = self.submit(client, "register", sub)
        if result.status_code == 409:
            result = self.submit(client, "login", sub)
        self.assertEqual(result.status_code, 200, result.text)
        cookie = result.headers["set-cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=lax", "__Host-ragforge"):
            self.assertIn(flag, cookie)
        me = client.get("/api/me").json()
        self.assertEqual(me["email"], sub.lower() + "@example.org")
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

    def test_captcha_binding_one_use_expiry_and_origin(self):
        data = {"email":"one@example.org", "password":"Not an actual secret", "captcha":"452813"}
        def register(client, origin=BASE):
            return client.post("/auth/register", headers={"origin":origin}, json=data)
        self.a.get("/auth/captcha")
        self.assertEqual(register(self.b).status_code, 400)
        self.assertEqual(register(self.a, "https://untrusted.invalid").status_code, 403)
        data["captcha"] = "WRONG"
        self.assertEqual(register(self.a).status_code, 400)
        data["captcha"] = "452813"
        self.assertEqual(register(self.a).status_code, 400)
        self.a.get("/auth/captcha")
        with patch("v2.hosting.time.monotonic", return_value=10**12):
            self.assertEqual(register(self.a).status_code, 400)
        self.assertEqual(self.a.get("/api/history").status_code, 401)
        self.assertEqual(self.a.get("/auth/login").status_code, 405)

    def test_account_storage_recovery_and_verification(self):
        self.assertEqual(self.submit(self.a, password="short").status_code, 400)
        data = self.submit(self.a).raise_for_status().json()
        code = data["recovery"]
        saved = next(self.root.rglob("*.account")).read_bytes()
        self.assertNotIn(b"Only local", saved)
        self.assertNotIn(code.encode(), saved)
        self.assertIn(b"$argon2id$", main.state.cipher.decrypt(saved))
        main.app.state.accounts = PasswordAccounts(AppState(self.root, self.key))
        self.assertEqual(self.submit(self.b, "login", password="wrong").status_code, 401)
        self.assertEqual(self.submit(self.b, "recover", recovery="bad").status_code, 401)
        new = "A new temporary passphrase"
        self.submit(self.b, "recover", recovery=code, password=new).raise_for_status()
        self.assertEqual(self.a.get("/api/history").status_code, 401)
        self.assertEqual(self.submit(self.a, "recover", recovery=code).status_code, 401)
        self.assertEqual(self.submit(self.a, "login").status_code, 401)
        self.submit(self.a, "login", "a", password=new).raise_for_status()

    def test_old_account_needs_private_grant(self):
        key = hosting.digest("account:a@example.org")
        old = hosting.digest("previous-id")
        main.app.state.accounts.grants = {key: {"proof":hosting.digest("private"), "owner":old}}
        self.assertEqual(self.submit(self.a).status_code, 403)
        self.assertEqual(self.submit(self.b, sub="B", setup="private").status_code, 400)
        self.submit(self.a, setup="private").raise_for_status()
        self.assertEqual(self.submit(self.b, setup="private").status_code, 409)
        self.a.headers["X-CSRF-Token"] = self.a.get("/api/me").json()["csrf"]
        self.a.post("/api/chat", json={"message":"private"}).raise_for_status()
        self.assertEqual(len(main.state.history(old)), 1)

    def test_consent_before_account_creation_and_old_sign_in(self):
        for field in ("adult", "terms", "processing"):
            self.assertEqual(self.submit(self.a, **{field:False}).status_code, 428)
        self.assertEqual(list(self.root.rglob("*.account")), [])
        self.login(self.a)
        self.assertTrue(main.app.state.accounts._read(hosting.digest("account:a@example.org"))["agreement"]["version"])
        with patch("v2.accounts.POLICY_VERSION", "new"):
            self.assertEqual(self.submit(self.b, "login", adult=False).status_code, 428)
            self.assertEqual(self.b.get("/api/me").status_code, 401)
            self.submit(self.b, "login").raise_for_status()

    def test_erase_confirmation_credentials_session_and_owner_boundary(self):
        self.login(self.a)
        self.login(self.b, "B")
        for client in (self.a, self.b):
            client.post("/api/chat", json={"message": "Private"}).raise_for_status()
        self.assertEqual(self.submit(self.a, "erase").status_code, 400)
        self.assertEqual(self.submit(self.a, "erase", confirm_delete=True, password="wrong").status_code, 401)
        self.assertEqual(len(list(self.root.rglob("*.rf"))), 2)
        account = main.app.state.accounts._read(hosting.digest("account:a@example.org"))
        old = account["owner"] + "_" + hosting.digest("default")
        snapshot = main.state._read(old)
        with TestClient(main.app, base_url=BASE) as other:
            self.login(other)
            self.submit(self.a, "erase", confirm_delete=True, adult=False, terms=False, processing=False).raise_for_status()
            self.assertEqual(other.get("/api/me").status_code, 401)
        self.assertEqual(self.a.get("/api/me").status_code, 401)
        self.assertEqual(self.submit(self.a, "login").status_code, 401)
        self.assertEqual(len(list(self.root.rglob("*.rf"))), 1)
        self.assertEqual(len(list(self.root.rglob("*.account"))), 1)
        self.assertEqual(len(self.b.get("/api/history").json()["chats"]), 1)
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            main.state._save(old, snapshot)

    def test_recovery_deletion_and_migration_link_retirement(self):
        key = hosting.digest("account:a@example.org")
        main.app.state.accounts.grants = {key: {"proof":hosting.digest("private"), "owner":hosting.digest("old")}}
        code = self.submit(self.a, setup="private").json()["recovery"]
        self.submit(self.b, "erase", password="", recovery=code, confirm_delete=True).raise_for_status()
        self.assertEqual(self.submit(self.b, setup="private").status_code, 400)
        self.submit(self.b).raise_for_status()
        self.assertNotEqual(main.app.state.accounts._read(key)["owner"], hosting.digest("old"))

    def test_captcha_audio_and_public_pages(self):
        self.assertEqual(self.a.get("/auth/audio").status_code, 400)
        self.a.get("/auth/captcha").raise_for_status()
        wav = self.a.get("/auth/audio").raise_for_status()
        self.assertEqual(wav.content[:4], b"RIFF")
        self.assertIn("no-store", wav.headers["cache-control"])
        self.assertEqual(self.b.get("/auth/audio").status_code, 400)
        titles = set()
        for path in ("", "mobile", "privacy", "terms", "cookies", "refunds", "about", "licenses", "delete-account"):
            body = self.a.get("/"+path).raise_for_status().text
            self.assertIn('name="description"', body)
            self.assertIn('rel="icon"', body)
            titles.add(body.partition("<title>")[2].partition("</title>")[0])
        self.assertEqual(len(titles), 9)
        lost = self.a.get("/missing/page")
        self.assertEqual(lost.status_code, 404)
        self.assertIn("Page not found", lost.text)
        self.assertEqual(self.a.get("/api/history").status_code, 401)

    def test_no_password_in_validation_error(self):
        private = "secret" * 55
        error = self.submit(self.a, password=private)
        self.assertEqual(error.status_code, 422)
        self.assertNotIn(private, error.text)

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
