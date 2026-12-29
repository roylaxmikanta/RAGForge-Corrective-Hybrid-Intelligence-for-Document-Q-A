"""Voice, source attribution, and mobile session boundaries without network access."""
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from fastapi.testclient import TestClient
from v2 import main, voice
from v2.pipeline import run_chat
from v2.state import ChatStore


def sample_wav(seconds):
    data = BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(b"\0\0" * 16000 * seconds)
    return data.getvalue()


def ask(q, texts, language=None):
    store = ChatStore(dict(documents=[], chunks=[
        dict(page_content=text, metadata=dict(doc_id=str(n), file_name=f"paper{n}.pdf", page=n))
        for n, text in enumerate(texts)
    ]))
    events = list(run_chat("check", q, store, [], language))
    return ("".join(e["content"] for e in events if e["type"] == "token"),
            next(e for e in events if e["type"] == "result"))


class GroundingTests(unittest.TestCase):
    def test_fast_path_and_no_spurious_references(self):
        with patch("v2.pipeline.get_llm", side_effect=AssertionError), \
                patch("v2.state.get_embeddings", side_effect=AssertionError):
            answer, meta = ask("What is the harbor access code?", [
                "Dogs are popular pets.", "The harbor access code is MAPLE-729. The station closes at 3."])
        self.assertEqual(answer, "The harbor access code is MAPLE-729.")
        self.assertEqual([r["page"] for r in meta["sources"]], ["2"])
        self.assertNotIn("confidence", meta)

    def test_abstain_if_absent(self):
        answer, meta = ask("What is the capital of France?", ["Ferries leave at noon."])
        self.assertNotIn("Paris", answer)
        self.assertEqual(meta["route"], "documents_no_match")
        self.assertFalse(meta["sources"])

    def test_bengali_question_in_bengali_document(self):
        answer, meta = ask("ফেরি কখন ছাড়ে?", ["ফেরি দুপুরে ছাড়ে।"])
        self.assertEqual(answer, "ফেরি দুপুরে ছাড়ে।")
        self.assertEqual(meta["language"], "bn")

    def test_identifiers_must_survive_translation(self):
        with patch("v2.pipeline.translate", side_effect=[["What is the code?"], ["কোড হল PINE-729।"]]):
            answer, meta = ask("কোড কী?", ["The code is MAPLE-729."], "bn")
        self.assertIn("MAPLE-729", answer)
        self.assertFalse(meta["translated"])

    def test_reject_invented_numbers_in_translation(self):
        with patch("v2.pipeline.translate", side_effect=[["What is the price?"], ["দাম ৯৯ টাকা।"]]):
            answer, meta = ask("দাম কত?", ["The price is 20."], "bn")
        self.assertEqual(answer, "The price is 20.")
        self.assertEqual(meta["language"], "en")
        self.assertEqual(meta["requested_language"], "bn")


class VoiceTests(unittest.TestCase):
    def test_bounds_and_formats(self):
        self.assertGreater(len(voice.decode(sample_wav(1))), 15000)
        for data in (sample_wav(32), b"not audio"):
            with self.assertRaises(ValueError):
                voice.decode(data)

    def test_detected_language(self):
        from fastapi import UploadFile
        with patch("v2.voice.recognizer") as model:
            model.return_value.transcribe.return_value = (
                [SimpleNamespace(text="ফেরি কখন ছাড়ে?")], SimpleNamespace(language="bn", language_probability=.91))
            result = voice.transcribe(UploadFile(BytesIO(sample_wav(1))), "auto")
        self.assertEqual(result["language"], "bn")
        self.assertIn("ফেরি", result["text"])
        self.assertIsNone(model.return_value.transcribe.call_args.kwargs["language"])

    def test_login_gate_and_install_resources(self):
        with TestClient(main.app, base_url="http://127.0.0.1") as client:
            mobile = client.get("/mobile")
            self.assertIn("mobile.webmanifest", mobile.text)
            self.assertIn("/auth/login?mobile=1", mobile.text)
            self.assertNotIn("chatForm", mobile.text)
            self.assertEqual(client.get("/static/mobile.webmanifest").json()["start_url"], "/mobile")
            self.assertEqual(client.get("/mobile-sw.js").status_code, 200)
            for size in [192, 512]:
                png = client.get(f"/static/icon-{size}.png").content
                self.assertEqual(int.from_bytes(png[16:20], "big"), size)
            for endpoint in ("speak", "transcribe"):
                self.assertEqual(client.post("/api/voice/" + endpoint).status_code, 401)
            self.assertEqual(client.get("/api/history").status_code, 401)
