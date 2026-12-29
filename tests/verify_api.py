"""Exercise the public sign-in gate or end-to-end local routes with temporary accounts."""
import json
import re
from pathlib import Path
import sys
from uuid import uuid4
from urllib.parse import urlsplit

import httpx

from sample_pdf import pdf

base = sys.argv[1].rstrip("/") + "/"
phase = sys.argv[2] if len(sys.argv) > 2 else "check"
public = base.startswith("https://")
state_file = Path(".ragforge") / ("public-test.json" if public else "local-test.json")
headers = {"ngrok-skip-browser-warning": "1"}
options = dict(base_url=base, headers=headers, timeout=150.0, trust_env=False)
a, b = httpx.Client(**options), httpx.Client(**options)
key = "test_" + uuid4().hex
sample = pdf("Harbor access code is MAPLE-729. The ferry leaves at noon.")
question = "What is the harbor access code in the document?"


def status(client):
    result = client.get("api/status").raise_for_status().json()
    assert result["app"] == "RAGForge" and result["isolated"]
    return result


def ask(path, body):
    with a.stream("POST", path, json=body) as response:
        response.raise_for_status()
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[5:]) for line in response.iter_lines() if line.startswith("data:")]
    assert events[-1]["type"] == "done", events[-1].get("message")
    answer = "".join(e["content"] for e in events if e["type"] == "token")
    result = next(e for e in events if e["type"] == "result")
    # The model often uses a non-breaking hyphen in codes when formatting Markdown.
    answer = re.sub(r"[\u2010-\u2014]", "-", answer)
    print(result["route"], len(events), "events", answer[:140].encode("ascii", "replace").decode())
    return answer, result


def login(client, code):
    assert urlsplit(base).hostname == "127.0.0.1"
    for action in ("register", "login"):
        client.get("auth/captcha").raise_for_status()
        result = client.post("auth/" + action, headers={"Origin":base.rstrip("/")},
                             json={"email":code+"@example.org", "password":"Local fixture passphrase",
                                   "captcha":"452813","adult":True,"terms":True,"processing":True})
        if result.status_code != 409:
            result.raise_for_status()
            break
    client.headers["X-CSRF-Token"] = client.get("api/me").raise_for_status().json()["csrf"]


assert a.get("api/history").status_code == 401
assert b.post("api/chat", json={}).status_code == 401
assert b.post("api/voice/transcribe").status_code == 401
assert b.get("healthz").json()["login_required"]
if public:
    for route in ("", "mobile"):
        root = a.get(route).raise_for_status().text
        assert 'id="authForm"' in root and 'id="chatForm"' not in root
        assert "huggingface.co" not in root
    challenge = a.get("auth/captcha").raise_for_status()
    assert challenge.content.startswith(b"\x89PNG")
    assert "no-store" in challenge.headers["cache-control"]
    assert "__Host-rf_check" in challenge.headers["set-cookie"]
    invalid = a.post("auth/login", headers={"Origin":base.rstrip("/")},
                     json=dict(email="test@example.org",password="dummy",captcha=""))
    assert invalid.status_code == 400 and "CAPTCHA" in invalid.json()["detail"]
    print("PASS public email login, CAPTCHA, private endpoints")
    sys.exit()
login(a, "alice")
login(b, "bob")
if phase == "resume":
    saved = json.loads(state_file.read_text())
    key = saved["key"]
    # A new authenticated session must be able to restore history.
    assert status(a)["documents_loaded"]
    answer, result = ask(f"chats/{key}/ask", {"question": question})
    assert "MAPLE-729" in answer and result["sources"][0]["file_name"] == "harbor.pdf"
    a.delete(f"chats/{key}").raise_for_status()
    assert not status(a)["documents_loaded"]
    state_file.unlink()
    print("PASS reload index after restart")
    sys.exit()

assert not status(a)["documents_loaded"]
assert not status(b)["documents_loaded"]
cookie = next(c for c in a.cookies.jar if "ragforge" in c.name)
assert cookie.secure == public and cookie.has_nonstandard_attr("HttpOnly")
for path in ["docs", "openapi.json", ".env", "data/index.pkl"]:
    assert a.get(path).status_code == 404, path
assert a.post("api/delete_chat", json={"session_id": ".."}).status_code == 400
assert a.post("api/reset", json={}, headers={"Origin": "https://invalid.example"}).status_code == 403
assert a.post("api/chat", json={"message": " "}).status_code == 400
bad = a.post(f"chats/{key}/documents", files={"files": ("invalid.pdf", b"not a pdf")})
assert bad.json()["documents"][0]["status"] == "error"
uploaded = a.post("api/upload", params={"chat_id": key}, files={"files": ("harbor.pdf", sample)})
doc = uploaded.raise_for_status().json()["documents"][0]
assert doc["status"] == "ready" and doc["pages"] == 1
assert status(a)["documents_loaded"] and not status(b)["documents_loaded"]
b.delete(f"chats/{key}/documents/{doc['doc_id']}").raise_for_status()
b.post("api/delete_chat", json={"session_id": key}).raise_for_status()
assert status(a)["documents_loaded"]
print("PASS metadata, validation, cookie, isolation and origin checks")
if phase == "save":
    state_file.write_text(json.dumps({"key": key}))
    print("Saved synthetic restart check.")
    sys.exit()
try:
    answer, result = ask("api/chat", {"message": question, "session_id": key})
    assert result["route"] == "documents" and "MAPLE-729" in answer
    assert result["sources"][0]["file_name"] == "harbor.pdf"
    assert status(a)["active_sessions"] == 1 and status(b)["active_sessions"] == 0
    a.post("api/reset", json={"session_id": key}).raise_for_status()
    assert status(a)["active_sessions"] == 0
    summary, meta = ask(f"chats/{key}/ask", {"question": "Write a summary of my PDF"})
    assert meta["route"] == "summary" and "MAPLE-729" in summary
    a.post("api/delete_document", json={"name": "harbor.pdf", "session_id": key}).raise_for_status()
    assert not status(a)["documents_loaded"]
    print("PASS legacy chat, reset, summary, sources, last document deletion")
finally:
    a.delete(f"chats/{key}").raise_for_status()
