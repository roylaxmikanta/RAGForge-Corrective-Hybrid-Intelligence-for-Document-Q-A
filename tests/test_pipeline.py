"""RAGForge v2 router/pipeline tests (CLI) — typo-tolerant + small-doc aware.

Usage:
    python tests/test_pipeline.py <tiny.pdf> [second.pdf]

Requires the loopback test server.
Prints PASS/FAIL per case.
"""

import sys
import os
import json
import uuid
import urllib.request
import urllib.error
import http.cookiejar
from urllib.parse import urlsplit

BASE = os.environ.get("RAGFORGE_URL", "http://127.0.0.1:18751")
BASE = BASE.rstrip("/")
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
client.addheaders = [("ngrok-skip-browser-warning", "1")]


def upload(chat_id, path):
    b = "----ragforge" + uuid.uuid4().hex
    fn = os.path.basename(path); content = open(path, "rb").read()
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{fn}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + content + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(BASE + f"/chats/{chat_id}/documents", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        return json.load(client.open(req, timeout=300))
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode()[:200]}"}


def ask(chat_id, q, history=None):
    data = json.dumps({"question": q, "history": history or [], "regenerate": False}).encode()
    req = urllib.request.Request(BASE + f"/chats/{chat_id}/ask", data=data, headers={"Content-Type": "application/json"})
    route, sources, text, debug, buf = None, [], "", {}, ""
    for raw in client.open(req, timeout=300):
        buf += raw.decode("utf-8")
        while "\n\n" in buf:
            f, buf = buf.split("\n\n", 1)
            for line in f.split("\n"):
                if line.startswith("data:"):
                    ev = json.loads(line[5:].strip())
                    if ev["type"] == "token": text += ev.get("content", "")
                    elif ev["type"] == "result": route, sources, debug = ev.get("route"), ev.get("sources", []), ev.get("debug", {})
    return {"route": route, "sources": sources, "text": text, "debug": debug}


def names(r): return [os.path.basename(str(s.get("file_name") or s.get("source") or "")) for s in r["sources"]]
def delete_chat(c):
    try: client.open(urllib.request.Request(BASE + f"/chats/{c}", method="DELETE"), timeout=60)
    except Exception: pass


def main():
    if len(sys.argv) < 2:
        print("Usage: python tests/test_pipeline.py <tiny.pdf> [second.pdf]"); sys.exit(2)
    from httpx import Client
    if urlsplit(BASE).hostname != "127.0.0.1":
        raise ValueError("Use the local test server")
    with Client(base_url=BASE, trust_env=False) as session:
        session.get("/auth/captcha").raise_for_status()
        session.post("/auth/register", headers={"origin":BASE.rstrip("/")}, json={
            "email":uuid.uuid4().hex+"@example.org", "password":"Local fixture passphrase",
            "captcha":"452813","adult":True,"terms":True,"processing":True}).raise_for_status()
        client.addheaders += [("Cookie", "ragforge=" + session.cookies["ragforge"]),
                              ("X-CSRF-Token", session.get("/api/me").json()["csrf"])]
    tiny = sys.argv[1]; second = sys.argv[2] if len(sys.argv) > 2 else None
    a, b, e = "A_" + uuid.uuid4().hex[:8], "B_" + uuid.uuid4().hex[:8], "E_" + uuid.uuid4().hex[:8]
    R = []
    def check(n, c, d=""): R.append(c); print(f"[{'PASS' if c else 'FAIL'}] {n}  {d}")

    up = upload(a, tiny)
    check("setup: tiny uploaded", any(m.get("status") == "ready" for m in up.get("documents", [])), f"{up.get('documents')}")

    r = ask(a, "write a sammary")
    check("1 typo summary -> Summary", r["route"] == "summary" and len(r["sources"]) >= 1, f"route={r['route']} src={names(r)}")

    ok2 = all(ask(a, q)["route"] == "summary" for q in ["samary of my pdf", "summerise it", "tldr"])
    check("2 summary variants -> Summary", ok2)

    r = ask(a, "what are the responsibilities?")
    check("3 responsibilities -> Documents", r["route"] == "documents" and len(r["sources"]) >= 1, f"route={r['route']} src={names(r)}")

    r = ask(a, "explan this document")
    check("4 typo explain -> Summary", r["route"] == "summary", f"route={r['route']}")

    r = ask(a, "what is the capital of France?")
    check("5 unrelated -> abstain", r["route"] == "documents_no_match" and not r["sources"] and "Paris" not in r["text"], f"route={r['route']}")

    if second:
        upload(b, tiny); upload(b, second)
        r = ask(b, "samary of my pdf")
        check("6 two PDFs -> Summary per file", r["route"] == "summary" and len(set(names(r))) >= 2, f"route={r['route']} src={names(r)}")
    else:
        check("6 two PDFs -> Summary per file", True, "skipped (no second pdf)")

    r = ask(e, "summarize my pdf")
    check("7 no docs -> request upload", r["route"] == "documents_no_match" and "Upload" in r["text"], f"route={r['route']}")

    for c in (a, b, e): delete_chat(c)
    ok = sum(R); print(f"\n{ok}/{len(R)} passed")
    sys.exit(0 if ok == len(R) else 1)


if __name__ == "__main__":
    main()
