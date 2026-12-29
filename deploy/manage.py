"""Manage only this checkout's worker. Never kill a process by name or by port."""
import json
import msvcrt
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".ragforge"
PORT_FILE = RUNTIME / "port"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def running():
    with (RUNTIME / "worker.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        return False


def background(args, name):
    with (RUNTIME / (name + ".log")).open("ab") as log:
        return subprocess.Popen(
            args, cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        )


def check(url):
    def get(path):
        req = urllib.request.Request(url + path, headers={"ngrok-skip-browser-warning": "1"})
        with HTTP.open(req, timeout=15) as res:
            if res.url != url + path:
                raise RuntimeError("Unexpected redirect")
            return res.read()

    status = json.loads(get("healthz"))
    if not (status.get("app") == "RAGForge" and status.get("login_required")
            and b'id="signIn"' in get("") and b"login" in get("static/login.js")
            and b".composer" in get("static/styles.css")):
        raise RuntimeError("App identity, session isolation or static asset check failed")


def start_local():
    port = int(PORT_FILE.read_text()) if PORT_FILE.exists() else 18746
    child = None
    if not running():
        for asset in ("index.html", "app.js", "styles.css"):
            if not (ROOT / "v2" / "static" / asset).stat().st_size:
                raise RuntimeError("Missing frontend " + asset)
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
        PORT_FILE.write_text(str(port))
        print("Starting RAGForge and checking the cached CPU models...", flush=True)
        child = background([sys.executable, "-m", "deploy.server", str(port)], "server")
    url = f"http://127.0.0.1:{port}/"
    deadline = time.monotonic() + 1200
    while time.monotonic() < deadline:
        if child and child.poll() is not None:
            break
        try:
            check(url)
            print("Local", url, flush=True)
            return url
        except OSError:
            time.sleep(1)
    raise RuntimeError("Worker startup failed. Check .ragforge/server.log and the model cache.")


def stop_local():
    if running():
        (RUNTIME / "stop").touch()
        deadline = time.monotonic() + 150
        while running():
            if time.monotonic() > deadline:
                raise RuntimeError("Worker is still draining active requests.")
            time.sleep(0.4)
    print("RAGForge stopped. Saved indexes are preserved.")


def main(action):
    if action == "stop":
        from deploy.tunnel import unpublish
        try:
            unpublish()
        finally:
            stop_local()
        return
    local = start_local()
    if action == "local":
        return
    from deploy.tunnel import publish
    public = publish(local, background, check)
    print("Verified public site", public)
    print("Choose Visit Site if ngrok asks. You can close this window.")


if __name__ == "__main__":
    RUNTIME.mkdir(exist_ok=True)
    try:
        with (RUNTIME / "launcher.lock").open("a+b") as launcher:
            launcher.seek(0)
            msvcrt.locking(launcher.fileno(), msvcrt.LK_NBLCK, 1)
            main(sys.argv[1])
    except Exception as error:
        print("RAGForge:", error, file=sys.stderr)
        sys.exit(1)
