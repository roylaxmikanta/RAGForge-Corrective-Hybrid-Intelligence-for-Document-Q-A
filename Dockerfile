FROM python:3.11-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd -m -u 1000 user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH
USER user

COPY --chown=user . /app

EXPOSE 7860
CMD ["uvicorn", "v2.main:app", "--host", "0.0.0.0", "--port", "7860"]