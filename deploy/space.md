---
title: RAGForge
emoji: 📚
colorFrom: yellow
colorTo: gray
sdk: gradio
sdk_version: 6.34.0
app_file: space_app.py
python_version: "3.11"
hf_oauth: true
hf_oauth_scopes:
  - email
hf_oauth_expiration_minutes: 480
license: mit
preload_from_hub:
  - Systran/faster-whisper-small model.bin,config.json,tokenizer.json,vocabulary.txt
  - facebook/m2m100_418M pytorch_model.bin,config.json,generation_config.json,sentencepiece.bpe.model,special_tokens_map.json,tokenizer_config.json,vocab.json

---

# RAGForge

[Web app](https://kantalaxmiroy-ragforge.hf.space/) · [Installable mobile app](https://kantalaxmiroy-ragforge.hf.space/mobile)

Open either link in a new tab and sign in with your verified Hugging Face email. Use non-sensitive PDFs. Questions, replies and extracted text are stored in an encrypted private bucket until you delete the chat. A shared ZeroGPU quota applies.

[Source and setup](https://github.com/roylaxmikanta/RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A)
