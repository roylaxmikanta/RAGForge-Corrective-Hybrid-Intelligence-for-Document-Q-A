# RAGForge

**[Web app](https://kantalaxmiroy-ragforge.hf.space/)** · **[Installable mobile app](https://kantalaxmiroy-ragforge.hf.space/mobile)** · [Space](https://huggingface.co/spaces/kantalaxmiroy/ragforge) · [Setup](#local-setup) · [Tests](#verification)

Ask questions by voice or text about one or more searchable PDFs. Check the original passages and page references below an answer or open **Inspector** to review retrieval and timings.

## Using the app

1. Open the direct app link in a new tab. Choose **Sign in with Hugging Face**. Use a free account with a verified email and allow email access.
2. Upload a PDF and ask a question. Scanned pages need OCR first. To dictate, tap the microphone, allow access, speak for up to 30 seconds and tap stop. Review the transcript and press Send. Choose a language manually if Auto gets it wrong. **Read back** plays replies to voice questions. Tap the speaker to listen again or if autoplay is blocked.
3. Search previous questions and answers with **Search chats** or Ctrl+K. The sidebar shows the signed-in email. Open it with the menu button on a phone.
4. Sign in with the same account on another device to recover saved chats. Use **Sign out** on shared devices. This ends the app session. Sign out of Hugging Face separately if the browser is shared.

## Install on a phone

Open the [mobile app](https://kantalaxmiroy-ragforge.hf.space/mobile) directly in the browser. On Android choose **Install app** or **Add to Home screen** in Chrome. On iPhone use **Share → Add to Home Screen** in Safari. This is an installable web app that needs internet access. It shares the web account and history. If a chat app's built-in browser blocks the microphone or sign-in, open the link in Chrome or Safari.

## Privacy and limits

- Use non-sensitive PDFs. The server processes document text, questions and replies. It removes temporary uploads after processing. Chat records include extracted text, citations, message history, document names and inspector data. Removing a PDF keeps existing replies and citations. Delete the whole chat to remove its saved record.
- The hosted app uses [Hugging Face OAuth](https://huggingface.co/docs/hub/spaces-oauth) with PKCE and checks email verification. History is scoped to the provider's stable account ID. Anonymous browser data from older versions is never assigned to a new user. Only layout and theme preferences are written to browser storage.
- Records are encrypted on the server using Fernet and stored in a [private mounted bucket](https://huggingface.co/docs/hub/spaces-storage). The server has the decryption key. The app keeps short-lived sessions in memory. After a restart, sign in again. Never publish the data bucket, keys or local runtime folder.
- Voice recordings are transcribed on the server by [faster-whisper](https://huggingface.co/Systran/faster-whisper-small) and discarded. Sent transcripts are saved as questions. Playback uses an installed device voice or eSpeak NG on the server. Voices depend on language and device. The app does not clone a speaker.
- For supported language pairs, [M2M100](https://huggingface.co/facebook/m2m100_418M) translates questions and excerpts. Language detection and translation can make mistakes, especially with short questions, mixed languages, names or similar writing systems. Check the original citation. If translation fails or changes a protected number or code, the original passage is shown.
- The Space uses [ZeroGPU](https://huggingface.co/docs/hub/spaces-zerogpu) with Qwen2.5-0.5B-Instruct and no paid API fallback. When a GPU is unavailable the same model runs on the server CPU. Cold starts, queues and CPU generation can delay answers. Check important facts against the source pages. The small model can miss details, especially in long documents.
- Each request allows up to ten PDFs and 25 MiB including multipart overhead. A chat holds up to 1,500 text chunks. Each account can upload PDFs and voice recordings a combined six times per minute. Other changes, speech playback requests to the server and questions share a limit of thirty requests per minute.

## How it works

FastAPI streams answer events. A strong word match returns a source passage directly. Less certain queries use cross-encoder reranking, with FAISS and BM25 indexes built on demand for larger documents. When evidence is too weak the app asks for a more specific question or a relevant PDF. Summaries select representative excerpts per document. The language model can rank sentence IDs for longer inputs. Only selected passages or their translations appear in the answer. Retrieval can still miss a relevant passage or return one that does not fully answer the question.

The deployed application uses `space_app.py` and the current v2 and rag packages. The original Streamlit entry point and the historical hf_deploy snapshot lack the hosted access controls. Do not publish those entry points.

## Local setup

Use Python 3.11 and Git. Install the eSpeak NG command-line program on PATH for server speech fallback. The hosted Space installs it through packages.txt. Allow disk space for the speech and translation models, which download on first use locally. In PowerShell run

```powershell
git clone https://github.com/roylaxmikanta/RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A.git
Set-Location RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "from rag.embeddings import get_embeddings; from rag.reranker import get_reranker; get_embeddings(); get_reranker()"
```

The last command caches the embedding and reranking models. Register a [Hugging Face OAuth app](https://huggingface.co/docs/hub/oauth) with openid, profile and email scopes and the exact callback URL http://127.0.0.1:8000/auth/callback. Set OAUTH_CLIENT_ID and, if issued, OAUTH_CLIENT_SECRET in a local .env file. Set RAGFORGE_LOCAL_MODEL=Qwen/Qwen2.5-0.5B-Instruct for local inference. Omitting that setting selects the optional Groq backend, which requires your own API key and may incur charges.

```powershell
.\.venv\Scripts\python.exe -m uvicorn v2.main:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

Open http://127.0.0.1:8000/ in your browser. Preserve the ignored .ragforge/accounts directory including local.key. Use one worker. The optional Windows ngrok launchers also require pre-cached models, a dedicated ngrok Free development domain, and matching OAuth callback URLs for port 18746 and the public host. Run Set-RAGForge-Account.cmd to configure the dedicated tunnel. Use Stop-RAGForge.cmd to close it. The hosted Space is independent of these launchers.

## Space maintenance

The deployment uses a Gradio ZeroGPU Space, the metadata in deploy/space.md and one private read-write bucket mounted at /data. Set RAGFORGE_DATA_DIR=/data and RAGFORGE_LOCAL_MODEL=Qwen/Qwen2.5-0.5B-Instruct as Space variables. Set RAGFORGE_DATA_KEY once as a Space secret using a Fernet key. Changing or losing it makes existing records unreadable. Keep the Space's OAuth configuration enabled.

After testing, an authenticated maintainer with huggingface_hub 2.3 or later can publish the runtime from the repository root with `python deploy/space.py kantalaxmiroy/ragforge`. The publisher checks the hardware and bucket privacy and uploads source files only. Public access to the Space must never make the bucket public.

## Verification

From the repository root run the unit tests, then start the isolated loopback test server in one terminal. This server simulates the identity provider on a temporary store. It is excluded from the deployment. Never expose it to a network.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
$env:PYTHONPATH = "."
$env:RAGFORGE_LOCAL_MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
.\.venv\Scripts\python.exe -c "from rag.llm import get_llm; get_llm()"
.\.venv\Scripts\python.exe tests/local_server.py
```

In a second terminal run

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe tests/verify_api.py http://127.0.0.1:18751/
.\.venv\Scripts\python.exe tests/verify_browser.py http://127.0.0.1:18751/
.\.venv\Scripts\python.exe tests/verify_api.py https://kantalaxmiroy-ragforge.hf.space/
```

The browser test uses desktop and mobile viewports. The public smoke test checks the sign-in requirement and requested scopes. It never asks for real user credentials.

[MIT license](LICENSE) · Laxmikanta Roy
