"""Gradio ZeroGPU entry point. The FastAPI app owns authentication and storage."""
import logging
import time
import os

# Configure before SDK initialization. No tracing of user prompts on the hosted app.
os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1",
                  GRADIO_ANALYTICS_ENABLED="False", LANGCHAIN_TRACING_V2="false",
                  LANGCHAIN_TRACING="false", LANGSMITH_TRACING="false")

import spaces  # Must initialize before any torch imports.
import gradio as gr
import uvicorn

from rag.llm import get_llm, LOCAL_MODEL
from rag.local_llm import LocalModel
from v2.main import app, state
from v2.hosting import PUBLIC_HOST

if not (PUBLIC_HOST and LOCAL_MODEL):
    raise RuntimeError("Missing host or local model settings.")

state.check_storage()
model = get_llm()
cpu_generate = model.generate
accelerated = LocalModel(LOCAL_MODEL)
accelerated.model.to("cuda")
retry_after = 0.0


@spaces.GPU(duration=30)
def inference(messages):
    return accelerated.generate(messages)


def generate(messages):
    global retry_after
    if time.monotonic() >= retry_after:
        try:
            return inference(messages)
        except Exception as exc:
            logging.warning("GPU unavailable (%s). Using local CPU inference.", type(exc).__name__)
            # Back off after a worker failure. Per-user quota errors are independent.
            if type(exc).__name__ == "ZeroGPUTaskException":
                retry_after = time.monotonic() + 300
    return cpu_generate(messages)


# Use the same GPU task for document answers and the internal Gradio interface.
model.generate = generate
with gr.Blocks(analytics_enabled=False) as engine:
    prompt = gr.JSON(visible=False)
    result = gr.Textbox(visible=False)
    gr.Button("Generate", visible=False).click(inference, inputs=prompt, outputs=result, api_visibility="private")

app = gr.mount_gradio_app(app, engine, path="/engine", ssr_mode=False, run_history=False,
                          enable_monitoring=False, show_error=False, mcp_server=False,
                          blocked_paths=[str(state.root)], footer_links=[])

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=7860, access_log=False, server_header=False,
                proxy_headers=False, log_level="warning", limit_concurrency=32)
