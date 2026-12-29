"""Loopback-only fixture for browser/API tests. Never package this file in a Space."""
import os
import tempfile
from unittest.mock import patch


if __name__ == "__main__":
    if os.getenv("SPACE_ID"):
        raise SystemExit("Test fixture cannot run on Spaces")
    import uvicorn

    # Only this loopback fixture uses a predictable image challenge.
    with tempfile.TemporaryDirectory() as directory:
        os.environ["RAGFORGE_DATA_DIR"] = directory
        os.environ.pop("RAGFORGE_ACCOUNT_CLAIMS", None)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["OMP_NUM_THREADS"] = "3"
        from v2.main import app
        with patch("v2.hosting._captcha_code", return_value="452813"), patch("v2.hosting.PUBLIC_HOST", ""):
            uvicorn.run(app, host="127.0.0.1", port=18751, proxy_headers=False, access_log=False)
