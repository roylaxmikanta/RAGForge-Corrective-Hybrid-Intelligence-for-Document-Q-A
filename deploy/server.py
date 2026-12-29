"""One loopback worker. A checkout-local flag requests a graceful shutdown."""
import asyncio
import logging
import msvcrt
import os
from pathlib import Path
import socket
import sys

runtime = Path(".ragforge").resolve()


async def run(listener):
    if (runtime / "account.dpapi").exists():
        from deploy.tunnel import domain
        os.environ["RAGFORGE_HOST"] = domain()
    os.environ.update(RAGFORGE_DATA_DIR=str(runtime / "accounts"),
                      HF_HUB_OFFLINE="1", HF_HUB_DISABLE_PROGRESS_BARS="1",
                      OMP_NUM_THREADS="3", TOKENIZERS_PARALLELISM="false")
    logging.disable(logging.INFO)
    print("Loading server dependencies...", flush=True)
    import uvicorn
    from v2.main import app
    from rag.embeddings import get_embeddings
    from rag.reranker import get_reranker
    from rag.llm import get_llm

    # Fail before publishing if the key, cached models or libraries are missing.
    get_llm()
    print("Loading embeddings...", flush=True)
    get_embeddings().embed_query("RAGForge startup")
    print("Loading reranker...", flush=True)
    get_reranker().predict([["RAGForge", "startup"]])
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=int(sys.argv[1]), proxy_headers=False, access_log=False,
        server_header=False, log_level="warning", limit_concurrency=32,
        timeout_graceful_shutdown=120,
    ))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    while not task.done():
        if (runtime / "stop").exists():
            server.should_exit = True
        await asyncio.sleep(0.3)
    await task


if __name__ == "__main__":
    with (runtime / "worker.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        (runtime / "stop").unlink(missing_ok=True)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("127.0.0.1", int(sys.argv[1])))
            asyncio.run(run(listener))
