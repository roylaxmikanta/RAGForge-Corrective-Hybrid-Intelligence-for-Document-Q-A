FROM python:3.11-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd -m -u 1000 user && chown user:user /app
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH
USER user

COPY --chown=user . /app

# Pre-download embedding + reranker models so the first request is fast.
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('all-MiniLM-L6-v2'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"

EXPOSE 7860
CMD ["uvicorn", "v2.main:app", "--host", "0.0.0.0", "--port", "7860"]