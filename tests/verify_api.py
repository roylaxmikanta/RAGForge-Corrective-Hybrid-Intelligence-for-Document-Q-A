"""Exercise the public sign-in gate or end-to-end local routes with the test identity provider."""
import json
import re
from pathlib import Path
import sys
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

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
    auth = client.get("auth/login")
    query = parse_qs(urlsplit(auth.headers["location"]).query)
    assert "email" in query["scope"][0]
    if not public:
        client.get("auth/callback", params=dict(code=code, state=query["state"][0]))
        client.headers["X-CSRF-Token"] = client.get("api/me").raise_for_status().json()["csrf"]


assert a.get("api/history").status_code == 401
assert b.post("api/chat", json={}).status_code == 401
assert b.get("healthz").json()["login_required"]
login(a, "alice")
if public:
    print("PASS public login gate and OAuth configuration")
    sys.exit()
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
