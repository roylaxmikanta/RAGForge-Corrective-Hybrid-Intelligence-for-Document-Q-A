"""LLM wrapper using Groq API.

Replaces Hugging Face Inference API with Groq for extremely fast inference.
"""

import os
from threading import Lock
from dotenv import load_dotenv
from langchain_core.globals import set_llm_cache
from langchain_core.caches import InMemoryCache
from langchain_groq import ChatGroq
from config import GROQ_LLM_MODEL

# Load environment variables from .env (for GROQ_API_KEY)
load_dotenv()

# Enable in-memory caching for all LLM calls globally
set_llm_cache(InMemoryCache(maxsize=128))

_llm = None
_lock = Lock()
LOCAL_MODEL = os.getenv("RAGFORGE_LOCAL_MODEL")


def get_llm():
    """Return a singleton ChatGroq instance.

    Connects to the Groq API.
    """
    global _llm
    if LOCAL_MODEL:
        with _lock:
            if _llm is None:
                from rag.local_llm import LocalModel
                _llm = LocalModel(LOCAL_MODEL)
            return _llm
    if _llm is None:
        if not os.environ.get("GROQ_API_KEY"):
            raise ValueError("GROQ_API_KEY is missing! Please add it to your .env file or Streamlit secrets.")

        _llm = ChatGroq(
            model_name=GROQ_LLM_MODEL,
            api_key=os.environ.get("GROQ_API_KEY"),
            temperature=0.0,
            timeout=90,
            max_retries=1,
        )
    return _llm
