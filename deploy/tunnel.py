"""Dedicated ngrok Free agent. Never change another project's agent or settings."""
import json
from pathlib import Path
import re
import socket
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".ragforge"
CONFIG = RUNTIME / "ngrok.yml"
ACCOUNT = RUNTIME / "account.dpapi"
STOP = RUNTIME / "tunnel-stop"
LOCK = RUNTIME / "tunnel.lock"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def active():
    # The agent supervisor keeps an exclusive Windows handle on this file.
    try:
        with LOCK.open("a+b"):
            return False
    except PermissionError:
        return True


def domain():
    if not ACCOUNT.exists():
        raise RuntimeError("Local mode. Run Set-RAGForge-Account.cmd with a dedicated Free account.")
    name = json.loads(ACCOUNT.read_text(encoding="ascii"))["domain"]
    excluded = RUNTIME / "excluded-domain"
    if not re.fullmatch(r"[a-z0-9-]+\.ngrok-free\.(dev|app)", name) or (
            excluded.exists() and name == excluded.read_text().strip()):
        raise RuntimeError("RAGForge requires its own assigned ngrok Free domain.")
    return name


def configuration(base, origin):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 4076))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return {
        "version": "3",
        "agent": {"web_addr": f"127.0.0.1:{port}", "update_check": False},
        "endpoints": [{"name": "ragforge", "url": base, "upstream": {"url": origin}, "inspect": False}],
    }


def verify_endpoint(config, base, origin):
    agent = config["agent"]["web_addr"]
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]{4,5}", agent):
        raise RuntimeError("Invalid RAGForge control port.")
    with HTTP.open(f"http://{agent}/api/endpoints", timeout=3) as response:
        entries = json.load(response)["endpoints"]
    return any(e["name"] == "ragforge" and e["url"] == base and e["upstream"]["url"] == origin
               and e.get("inspect") is False for e in entries)


def publish(local, background, check):
    base = "https://" + domain()
    origin = local.rstrip("/")
    child = None
    if not active():
        STOP.unlink(missing_ok=True)
        config = configuration(base, origin)
        CONFIG.write_text(json.dumps(config), encoding="ascii")
        child = background(["powershell.exe", "-NoProfile", "-File",
                            str(ROOT / "deploy" / "agent.ps1")], "agent")
    else:
        config = json.loads(CONFIG.read_text(encoding="ascii"))
    for _ in range(75):
        if child and child.poll() is not None:
            raise RuntimeError("Dedicated agent failed. Check the Free domain, token and .ragforge/agent.log.")
        try:
            if active() and verify_endpoint(config, base, origin):
                break
        except OSError:
            pass
        time.sleep(1)
    else:
        if child:
            unpublish()
        raise RuntimeError("No matching dedicated tunnel. Stop RAGForge before changing accounts.")
    for attempt in range(4):
        try:
            check(base + "/")
            return base + "/"
        except (OSError, ValueError, RuntimeError):
            if attempt == 3:
                raise
            time.sleep(2)


def unpublish():
    if active():
        STOP.touch()
        for _ in range(80):
            if not active():
                return
            time.sleep(0.25)
        raise RuntimeError("The dedicated agent is still shutting down.")
