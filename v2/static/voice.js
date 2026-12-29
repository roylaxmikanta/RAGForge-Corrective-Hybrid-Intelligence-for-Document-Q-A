"use strict";

// Voice requests use the same session and CSRF token as text questions.
let recording = null;
let detectedLanguage = null;
let speech = null;
const mic = $("micBtn"), language = $("voiceLanguage"), playback = $("voicePlayback");
const voiceNames = Intl.DisplayNames ? new Intl.DisplayNames(["en"], {type: "language"}) : { of: lang => lang };

function stopSpeech() {
  const active = speech;
  speech = null;
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  if (!active) return;
  active.abort.abort();
  active.btn?.classList.remove("active");
  if (active.audio) {
    active.audio.pause();
    URL.revokeObjectURL(active.audio.src);
  }
}

async function toggleSpeech(message, button) {
  const same = speech?.id === message.id;
  stopSpeech();
  if (same) return;
  const lang = message.language || "en";
  const text = stripMd(message.content).slice(0, 4000);
  if (!text) return;
  const active = speech = { id: message.id, btn: button, abort: new AbortController() };
  button?.classList.add("active");
  function done() { if (active === speech) stopSpeech(); }
  async function serverVoice() {
    if (speech !== active) return;
    try {
      let blob = message.audio;
      if (!blob) {
        const res = await api("/api/voice/speak", { method: "POST", signal: active.abort.signal,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ language: lang, text }) });
      if (!res.ok) throw new Error();
        blob = await res.blob();
      }
      delete message.audio;
      if (speech !== active) return;
      active.audio = new Audio(URL.createObjectURL(blob));
      active.audio.onended = done;
      active.audio.onerror = done;
      try { await active.audio.play(); }
      catch (error) {
        if (error.name === "NotAllowedError") message.audio = blob;
        throw error;
      }
    } catch (error) {
      if (speech !== active) return;
      done();
      toast(error.name === "NotAllowedError" ? "Tap the speaker to hear this answer." : "No voice available for this language.");
    }
  }
  if ("speechSynthesis" in window && "SpeechSynthesisUtterance" in window) {
    const voice = window.speechSynthesis.getVoices().find(v => v.localService && v.lang.toLowerCase().split(/[-_]/)[0] === lang);
    if (voice) {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.voice = voice;
      utterance.lang = voice.lang;
      utterance.onend = done;
      utterance.onerror = serverVoice;
      return window.speechSynthesis.speak(utterance);
    }
  }
  await serverVoice();
}

function resetRecorder(item) {
  clearTimeout(item.timer);
  item.stream?.getTracks().forEach(track => track.stop());
  if (item !== recording) return;
  recording = null;
  mic.classList.remove("listening");
  mic.setAttribute("aria-pressed", "false");
  mic.title = "Ask by voice";
  mic.setAttribute("aria-label", mic.title);
  language.disabled = false;
  updateComposer();
}

function cancelVoice() {
  detectedLanguage = null;
  if (!recording) return;
  const item = recording;
  item.abort.abort();
  if (item.recorder?.state === "recording") item.recorder.stop();
  resetRecorder(item);
  setStatus("");
}

async function transcribe(item) {
  if (item !== recording) return;
  item.stream.getTracks().forEach(t => t.stop());
  clearTimeout(item.timer);
  mic.disabled = true;
  mic.classList.remove("listening");
  setStatus("Transcribing…");
  try {
    const fd = new FormData();
    fd.append("audio", new Blob(item.data, {type: item.recorder.mimeType}), "question");
    fd.append("language", language.value);
    const res = await api("/api/voice/transcribe", {method: "POST", body: fd, signal: item.abort.signal});
    const data = await res.json();
    if (recording !== item || item.chat !== currentId) return;
    if (!res.ok) throw new Error(res.status === 429 ? "Voice limit reached. Try again in a minute." : data.detail || "Please try recording again.");
    detectedLanguage = data.language;
    chatInput.value = [chatInput.value.trim(), data.text].filter(Boolean).join(" ").slice(0, 8192);
    chatInput.dispatchEvent(new Event("input"));
    setStatus(voiceNames.of(data.language) + " · Check the transcript, then send.");
  } catch (error) {
    if (recording === item) setStatus(error.message || "Could not transcribe. Please retry.");
  } finally { resetRecorder(item); }
}

async function recordVoice() {
  if (recording) {
    if (recording.recorder?.state === "recording") recording.recorder.stop();
    return;
  }
  if (busy || !hasReadyDoc(currentChat())) return;
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    return setStatus("Recording needs a supported browser over HTTPS. You can type instead.");
  }
  stopSpeech();
  const item = recording = {chat: currentId, data: [], abort: new AbortController()};
  mic.disabled = language.disabled = chatInput.disabled = sendBtn.disabled = true;
  setStatus("Allow microphone access to start.");
  try {
    item.stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}});
    if (recording !== item || item.chat !== currentId) return resetRecorder(item);
    const type = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find(t => MediaRecorder.isTypeSupported(t));
    const r = item.recorder = new MediaRecorder(item.stream, type ? {mimeType: type} : {});
    r.ondataavailable = event => { if (event.data.size) item.data.push(event.data); };
    r.onstop = () => transcribe(item);
    r.onerror = () => { resetRecorder(item); setStatus("Recording failed. Please retry."); };
    r.start();
    item.timer = setTimeout(() => { if (r.state === "recording") r.stop(); }, 30000);
    mic.disabled = false;
    mic.classList.add("listening");
    mic.setAttribute("aria-pressed", "true");
    mic.title = "Stop recording";
    mic.setAttribute("aria-label", mic.title);
    setStatus("Listening · Tap stop when done (30 seconds max).");
  } catch {
    if (recording !== item) return;
    resetRecorder(item);
    setStatus("Microphone unavailable. Allow access or type your question.");
  }
}

mic.addEventListener("click", recordVoice);
language.addEventListener("change", () => { detectedLanguage = null; });
chatInput.addEventListener("input", () => { if (!chatInput.value.trim()) detectedLanguage = null; });
playback.addEventListener("change", () => { if (!playback.checked) stopSpeech(); });
window.addEventListener("pagehide", cancelVoice);
document.addEventListener("visibilitychange", () => { if (document.hidden) { cancelVoice(); stopSpeech(); } });
