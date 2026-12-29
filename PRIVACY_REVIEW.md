# RAGForge data and dependency review

Reviewed on 29 December 2026. This covers the hosted FastAPI app launched by `space_app.py`, including `/mobile`. The old Streamlit and deployment snapshots are outside the runtime. Recheck this review whenever the host, models, features or dependencies change.

## What runs and where

| Component | Data handled | Control and remaining limits |
| --- | --- | --- |
| First-party browser scripts | Account forms, display preferences, PDFs, questions, sources, microphone clips | No external scripts, tracking pixels, analytics, advertising, payment, reviews or email SDKs in the hosted templates. Scripts and API calls are restricted to this origin. External links leave the app when selected. |
| FastAPI, Starlette, Argon2, email-validator and cryptography | Login identifier, password, recovery proof and agreement | Email format checks skip DNS. The account lookup uses a derived key. Passwords are hashed. Session and challenge cookies are HTTP-only. The service holds the private volume key. Account data is readable by the server. |
| CAPTCHA and Pillow | Random challenge and a short-lived cookie | Generates images and audio on the server using packaged assets. The response does not embed the answer as alternate text. Challenge data expires in five minutes and submission consumes it. |
| Browser storage and mobile service worker | Device choice, optional appearance and layout | Essential cookies work without optional preferences. The choice itself remains on the device. Opt-out removes saved theme and sidebar values. The worker implements a network-first navigation with an offline notice and no Cache API. |
| PDF extraction, LangChain, FAISS, BM25 and cross-encoder | Temporary PDF, extracted text, queries, passages | Temporary uploads are removed after parsing. Indexes are built in memory. Durable chat records include extracted content, saved answers, evidence, diagnostics and any submitted feedback. New records avoid duplicate inspector excerpts. |
| Hugging Face Hub, Transformers, Gradio, Spaces and Qwen | Model downloads, hosting traffic, on-host passage ranking | Anonymous SDK telemetry, Gradio analytics and LangSmith tracing are disabled in the Space entry point. Hosting still processes network information. Model downloads contact the Hub. Hosting logs, caches and backups are outside the app's deletion controls. |
| Groq client | Optional for independent local installations | The Space requires a local model setting. The server selects that model before the optional remote backend. A separately configured remote deployment needs its own disclosure and review. |
| Faster Whisper, PyAV, M2M100, browser speech and eSpeak NG | Voice recording, transcript, text to translate or speak | Microphone access starts on request. The server discards the recording after transcription. Users can edit the transcript. Sent messages persist. Browser speech filters for local voices and otherwise uses the server. Device behavior depends on the browser and OS. |
| GitHub | Public source code and support posts | GitHub is only a link destination. Public posts must exclude account details and documents. The deletion form does not post to GitHub. |

## Account controls

- Registration and renewed agreements require an affirmative adult declaration, terms acceptance and processing consent. Only the agreement version and time are retained as evidence. A declaration cannot independently establish age. RAGForge does not offer a parental registration flow.
- The [deletion form](https://kantalaxmiroy-ragforge.hf.space/delete-account) accepts an email, password or recovery code, one-use CAPTCHA and explicit confirmation. A user can erase the account without accepting revised terms. Deletion removes that account's active chat files, credential record, indexes and sessions. It blocks writes from late requests. A retired migration proof marker prevents the same setup link from reconnecting an old account.
- If an erasure fails, retry with the same credentials. The service does not report completion when the storage operation fails. Host backups, external copies, pre-existing public repository history and files saved by users are separate.
- The app sends no email. There is no mailing list or subscription. Before adding marketing mail, implement a working unsubscribe link and suppression handling, update the notices and obtain any required permission. Never reuse an account sign-in address as marketing consent.

## Artwork and licenses

The interface uses system fonts, in-project vector markup and project PNG icons. The server renders CAPTCHA images using the font included in the installed CAPTCHA distribution. The icons are compressed losslessly. [Notices](v2/static/notices.txt) accompany the interface and icon components. The CAPTCHA package retains its license in the installed distribution. Models and transitive dependencies keep their respective licenses. Review them separately before redistributing weights, fonts or a packaged server.

## Reproducing the checks

Run the [local tests](README.md#verification). The browser audit checks page metadata, same-page fragments, internal links, storage consent and withdrawal, keyboard focus, mobile navigation, overflow, account erasure and unexpected off-site browser requests. It uses local axe-core when installed. The production check skips account creation and deletion. Automated checks cannot establish legal compliance or full accessibility for every assistive technology.
