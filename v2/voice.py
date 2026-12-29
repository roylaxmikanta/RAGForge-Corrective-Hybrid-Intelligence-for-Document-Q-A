"""Authenticated voice I/O. Raw audio never enters the chat history."""
from functools import lru_cache
from io import BytesIO
import logging
import re
import os
import subprocess
from threading import Lock

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

voice = APIRouter(prefix="/api/voice")
log = logging.getLogger(__name__)
_asr_lock = Lock()
_translation_lock = Lock()
MAX_SECONDS = 30
WHISPER = os.getenv("RAGFORGE_WHISPER", "Systran/faster-whisper-small")
TRANSLATOR = os.getenv("RAGFORGE_TRANSLATOR", "facebook/m2m100_418M")


@lru_cache(maxsize=1)
def recognizer():
    from faster_whisper import WhisperModel
    return WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=3)


def decode(raw):
    """Decode only browser audio containers with a hard decoded length cap."""
    import av
    import numpy as np

    if raw.startswith(b"\x1aE\xdf\xa3"):
        kind = "matroska"
    elif raw.startswith(b"OggS"):
        kind = "ogg"
    elif raw.startswith(b"RIFF") and raw[8:12] == b"WAVE":
        kind = "wav"
    elif raw[4:8] == b"ftyp":
        kind = "mov"
    else:
        raise ValueError("Unsupported recording")
    frames = []
    total = 0
    convert = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with av.open(BytesIO(raw), format=kind, options={"protocol_whitelist": "pipe"}) as stream:
        for frame in stream.decode(audio=0):
            for sample in convert.resample(frame):
                total += sample.samples
                if total > (MAX_SECONDS + 1) * 16000:
                    raise ValueError("Recording is too long")
                frames.append(sample.to_ndarray().flatten())
    if total < 6400:
        raise ValueError("Recording is too short")
    return np.concatenate(frames).astype(np.float32) / 32768.0


@voice.post("/transcribe")
def transcribe(audio: UploadFile = File(...), language: str = Form("auto", pattern=r"^(auto|[a-z]{2})$")):
    try:
        samples = decode(audio.file.read())
    except Exception:
        raise HTTPException(400, "Record a clear question lasting 1 to 30 seconds.") from None
    try:
        with _asr_lock:
            segments, info = recognizer().transcribe(
                samples, language=None if language == "auto" else language,
                beam_size=2, temperature=0, condition_on_previous_text=False,
                vad_filter=True, vad_parameters={"min_silence_duration_ms": 500},
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:
        log.warning("Speech recognition failed (%s)", type(exc).__name__)
        raise HTTPException(503, "Voice is unavailable. Type your question or retry.") from None
    if not text:
        raise HTTPException(422, "No clear speech detected. Try again or select your language.")
    return {"text": text, "language": info.language, "probability": round(info.language_probability, 3)}


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language: str = Field(pattern="^[a-z]{2}$")


@voice.post("/speak")
def speak(req: Speech):
    # Prefer the browser's local device voice. This fallback has no external API.
    language = {"zh": "cmn", "en": "en-us", "pt": "pt-br"}.get(req.language, req.language)
    try:
        wav = subprocess.run(["espeak-ng", "-v", language, "-s", "155", "--stdout", "--stdin"],
                             input=req.text.encode(), capture_output=True, timeout=12, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(422, "No voice available for this language.") from None
    if not wav.startswith(b"RIFF") or len(wav) <= 44:
        raise HTTPException(422, "No speech generated.")
    # stdout is non-seekable, so eSpeak initially writes an unknown WAV length.
    wav = wav[:4] + (len(wav) - 8).to_bytes(4, "little") + wav[8:40] + (len(wav) - 44).to_bytes(4, "little") + wav[44:]
    return Response(wav, media_type="audio/wav")


@lru_cache(maxsize=1)
def translator():
    from transformers import M2M100ForConditionalGeneration, M2M100Tokenizer
    tok = M2M100Tokenizer.from_pretrained(TRANSLATOR)
    model = M2M100ForConditionalGeneration.from_pretrained(TRANSLATOR).eval().cpu()
    return tok, model


def translate(texts, source, target):
    """Batch short passages. Never silently use a different language."""
    if source == target or not texts:
        return texts
    import torch
    with _translation_lock, torch.inference_mode():
        tokenizer, model = translator()
        tokenizer.src_lang = source
        encoded = tokenizer(texts, return_tensors="pt", padding=True, truncation=True, max_length=512)
        output = model.generate(**encoded, forced_bos_token_id=tokenizer.get_lang_id(target),
                                max_new_tokens=192, num_beams=2, do_sample=False, no_repeat_ngram_size=4)
        return [s.strip() for s in tokenizer.batch_decode(output, skip_special_tokens=True)]


def language_of(text, default="en"):
    for script, lang in [("[\u0980-\u09ff]", "bn"), ("[\u0900-\u097f]", "hi"),
                         ("[\u0b80-\u0bff]", "ta"), ("[\u0c00-\u0c7f]", "te"),
                         ("[\u0d00-\u0d7f]", "ml"), ("[\u0a80-\u0aff]", "gu"),
                         ("[\u0a00-\u0a7f]", "pa"), ("[\u0600-\u06ff]", "ar"),
                         ("[\u3040-\u30ff]", "ja"), ("[\u4e00-\u9fff]", "zh"),
                         ("[\uac00-\ud7af]", "ko"), ("[\u0400-\u04ff]", "ru")]:
        if re.search(script, text):
            return lang
    return default
