"""Publish the web runtime only. Never upload the checkout or any user data."""
import sys
from pathlib import Path

from huggingface_hub import HfApi, CommitOperationAdd


def publish(repo):
    api = HfApi()
    info = api.space_info(repo)
    runtime = info.runtime.raw
    hardware = runtime.get("hardware") or {}
    if info.sdk != "gradio" or (hardware.get("requested") or hardware.get("current")) != "zero-a10g":
        raise RuntimeError("Expected a Gradio ZeroGPU Space")
    volumes = [v for v in runtime["volumes"] if v["type"] == "bucket" and v["mountPath"] == "/data"]
    if len(volumes) != 1 or not api.bucket_info(volumes[0]["source"]).private:
        raise RuntimeError("Expected a private data bucket")
    files = ["space_app.py", "config.py", "requirements.txt", "LICENSE", "packages.txt"]
    for pattern in ("rag/*.py", "v2/*.py", "v2/static/*.html", "v2/static/*.txt", "v2/static/*.css", "v2/static/*.js", "v2/static/*.webmanifest", "v2/static/icon-*.png"):
        files.extend(p.as_posix() for p in Path(".").glob(pattern))
    ops = [CommitOperationAdd(path_in_repo=f, path_or_fileobj=f) for f in files]
    ops.append(CommitOperationAdd(path_in_repo="README.md", path_or_fileobj="deploy/space.md"))
    return api.create_commit(repo_id=repo, repo_type="space", operations=ops,
                             parent_commit=info.sha, commit_message="Publish RAGForge privacy controls and accessibility updates")


if __name__ == "__main__":
    print(publish(sys.argv[1]).oid)
