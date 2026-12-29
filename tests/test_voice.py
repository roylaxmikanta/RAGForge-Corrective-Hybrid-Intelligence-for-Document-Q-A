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

    def test_slide_explanation_beats_title_for_typo_and_exact_question(self):
        texts = ["Dependency Parsing\n12", "Dependency Parsing\n• A method that assigns each word\n"
                 "a head and a grammatical relation.\n• More examples", "Dependency Parsing\nExamples"]
        for question in ("what is dependency persing", "tell me what is Dependency Parsing"):
            answer, meta = ask(question, texts)
            self.assertIn("a head and a grammatical relation", answer)
            self.assertEqual(meta["sources"][0]["page"], "2")
            self.assertEqual(len(meta["sources"]), 1)

    def test_substantive_sentence_later_in_same_pdf(self):
        store = ChatStore(dict(documents=[], chunks=[
            dict(page_content=text, metadata=dict(doc_id="book", file_name="lecture.pdf", page=n))
            for n, text in enumerate(["Dependency parsing\n12", "We discuss dependency parsing today.",
                "Dependency parsing identifies the grammatical relationships\nbetween words in a sentence."])
        ]))
        events = list(run_chat("demo", "What is dependency parsing?", store, []))
        match = next(e for e in events if e["type"] == "result")
        self.assertEqual(match["sources"][0]["page"], "3")
        self.assertIn("between words", match["sources"][0]["content"])

    def test_no_heading_or_single_word_echo(self):
        for text in ("Dependency Parsing", "Dependency Parsing ........ 12", "What is dependency parsing?"):
            _, meta = ask("What is dependency parsing?", [text])
            self.assertEqual(meta["route"], "documents_no_match")

    def test_labelled_slide_generates_explanation_with_separate_sources(self):
        pages = ["Image Processing\nConnects pixels to labels. Labels identify image regions.",
                 "Image Segmentation\nImage Segmentation\nInput: Picture x = pixels\nOutput: Image mask M"]
        store = ChatStore(dict(documents=[], chunks=[
            dict(page_content=text, metadata=dict(doc_id="notes", file_name="slides.pdf", page=n))
            for n, text in enumerate(pages)
        ]))
        events = list(run_chat("slide", "What is image segmentation?", store, []))
        answer = next(e["content"] for e in events if e["type"] == "token")
        meta = next(e for e in events if e["type"] == "result")
        self.assertIn("Image segmentation takes a picture as input and produces an image mask.", answer)
        self.assertEqual([s["page"] for s in meta["sources"]], ["2", "1"])
        self.assertIn("Output: Image mask M", meta["sources"][0]["content"])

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
            self.assertIn('id="registerTab"', mobile.text)
            self.assertIn('id="captcha"', mobile.text)
            self.assertNotIn("chatForm", mobile.text)
            self.assertEqual(client.get("/static/mobile.webmanifest").json()["start_url"], "/mobile")
            self.assertEqual(client.get("/mobile-sw.js").status_code, 200)
            for size in [192, 512]:
                png = client.get(f"/static/icon-{size}.png").content
                self.assertEqual(int.from_bytes(png[16:20], "big"), size)
            for endpoint in ("speak", "transcribe"):
                self.assertEqual(client.post("/api/voice/" + endpoint).status_code, 401)
            self.assertEqual(client.get("/api/history").status_code, 401)
