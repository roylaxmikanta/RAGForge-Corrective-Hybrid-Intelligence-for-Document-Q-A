"""Loopback-only fixture for browser/API tests. Never package this file in a Space."""
import os
import tempfile
from unittest.mock import patch


if __name__ == "__main__":
    if os.getenv("SPACE_ID"):
        raise SystemExit("Test fixture cannot run on Spaces")
    import uvicorn

    async def identity(code, *_):
        subject = {"test": "demo", "alice": "alice", "bob": "bob", "pipeline": "pipeline"}[code]
        return {"sub": subject, "email_verified": True, "email": subject + "@example.org"}

    with tempfile.TemporaryDirectory() as directory:
        os.environ["RAGFORGE_DATA_DIR"] = directory
        os.environ["OAUTH_CLIENT_ID"] = "local-tests"
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["OMP_NUM_THREADS"] = "3"
        from v2.main import app
        with patch("v2.hosting._userinfo", identity), patch("v2.hosting.PUBLIC_HOST", ""):
            uvicorn.run(app, host="127.0.0.1", port=18751, proxy_headers=False, access_log=False)
