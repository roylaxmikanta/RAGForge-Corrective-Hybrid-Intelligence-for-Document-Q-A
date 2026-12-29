FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd -m -u 1000 user && chown user:user /app
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH
USER user

COPY --chown=user config.py ./
COPY --chown=user rag/ rag/
COPY --chown=user v2/ v2/

EXPOSE 7860
CMD ["uvicorn", "v2.main:app", "--host", "0.0.0.0", "--port", "7860", "--no-access-log", "--no-proxy-headers"]