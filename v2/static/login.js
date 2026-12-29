"use strict";
(() => {
  const el = id => document.getElementById(id);
  const form = el("authForm"), password = el("password"), submit = el("signIn");
  const image = el("challengeImage"), error = el("loginError");
  const setup = new URLSearchParams(location.hash.slice(1)).get("setup") || "";
  if (location.hash) history.replaceState(null, "", location.pathname);
  let mode, working = false;

  const erase = location.pathname === "/delete-account";
  const agreement = ["adult", "terms", "processing"];
  function consent(show) {
    el("agreement").hidden = !show;
    for (const key of agreement) {
      el(key).required = show;
      if (!show) el(key).checked = false;
    }
  }
  let audio;
  function stopAudio() {
    if (audio) audio.pause();
    audio = null;
    el("audioChallenge").textContent = "Listen to digits";
  }
  el("audioChallenge").onclick = async () => {
    if (audio && !audio.paused) return stopAudio();
    const clip = audio = new Audio("/auth/audio?v=" + Date.now());
    clip.onended = stopAudio;
    try {
      await clip.play();
      el("audioChallenge").textContent = "Stop audio";
    } catch {
      if (audio === clip) {
        stopAudio();
        error.hidden = false;
        error.textContent = "Audio unavailable. Refresh the challenge and try again.";
      }
    }
  };
  window.addEventListener("pagehide", stopAudio);

  function switchMode(next) {
    if (working || mode === next) return;
    mode = next;
    consent(mode === "register");
    const login = mode === "login", recover = mode === "recover";
    el("loginTab").setAttribute("aria-pressed", login);
    el("registerTab").setAttribute("aria-pressed", mode === "register");
    el("authTitle").textContent = login ? "Welcome back" : recover ? "Reset password" : setup ? "Restore your chats" : "Create your account";
    el("authSubtitle").textContent = login ? "Sign in to ask your PDFs and find your chats."
      : recover ? "Use the private code you saved when you created your account."
      : setup ? "Use your original email and set a new RAGForge password."
      : "Use the same account on the web and your phone.";
    el("passwordLabel").textContent = login ? "Password" : recover ? "New password" : "Choose a password";
    el("recoverLink").hidden = !login;
    el("recoveryBox").hidden = !recover;
    el("recovery").required = recover;
    el("recovery").value = password.value = "";
    password.autocomplete = login ? "current-password" : "new-password";
    password.minLength = login ? 1 : 15;
    password.placeholder = login ? "" : "At least 15 characters";
    submit.textContent = login ? "Sign in" : recover ? "Reset password" : "Create account";
    if (erase) {
      el("authModes").hidden = true;
      el("authTitle").textContent = "Delete account";
      document.title = "Delete account | RAGForge";
      el("authSubtitle").textContent = "This removes your account and saved chats and signs you out everywhere. Use your password or a saved recovery code.";
      el("passwordLabel").textContent = "Password or recovery code";
      password.minLength = 1;
      password.placeholder = "";
      password.autocomplete = "current-password";
      el("eraseConsent").hidden = false;
      el("confirmDelete").required = true;
      submit.textContent = "Permanently delete my account";
      submit.classList.add("erase");
    }
    error.hidden = true;
  }

  function refresh() {
    stopAudio();
    submit.disabled = true;
    el("captcha").value = "";
    image.src = "/auth/captcha?v=" + Date.now();
  }
  image.onload = () => { submit.disabled = working; };
  image.onerror = () => {
    error.hidden = false;
    error.textContent = "Image unavailable. Wait a minute and tap refresh.";
  };
  el("refreshCaptcha").onclick = () => { if (!working) refresh(); };
  el("registerTab").onclick = () => switchMode("register");
  el("loginTab").onclick = () => switchMode("login");
  el("recoverLink").onclick = () => switchMode("recover");
  el("copyCode").onclick = async () => {
    try {
      await navigator.clipboard.writeText(el("newCode").value);
      el("copyCode").textContent = "Copied";
    } catch { el("newCode").select(); el("copyCode").textContent = "Code selected. Copy it manually."; }
  };
  const enter = () => location.replace(location.pathname);
  el("continueBtn").onclick = enter;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (working || submit.disabled) return;
    stopAudio();
    working = submit.disabled = true;
    error.hidden = true;
    try {
      const res = await fetch("/auth/" + mode, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ email: el("email").value, password: password.value,
          captcha: el("captcha").value, recovery: erase ? password.value : el("recovery").value,
          adult: el("adult").checked, terms: el("terms").checked,
          processing: el("processing").checked, confirm_delete: el("confirmDelete").checked,
          setup: mode === "register" ? setup : "" })
      });
      const data = await res.json();
      if (res.status === 428) consent(true);
      if (!res.ok || !data.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please try again.");
      form.reset();
      if (erase) {
        window.rfPreferences.clear();
        if ("BroadcastChannel" in window) new BroadcastChannel("rf-session").postMessage("logout");
        form.hidden = true;
        el("authTitle").textContent = "Account deleted";
        el("authTitle").tabIndex = -1;
        el("authTitle").focus();
        el("authSubtitle").innerHTML = 'Saved chats and account records removed. <a href="/">Return to sign in</a>';
        return;
      }
      if (!data.recovery) return enter();
      form.hidden = true;
      el("authTitle").textContent = mode === "recover" ? "Password reset" : "Account created";
      el("authSubtitle").textContent = "Save your recovery code in a password manager. It is shown only once and is the only way to reset your password. We do not send email.";
      el("newCode").value = data.recovery;
      el("saveRecovery").hidden = false;
      el("newCode").focus();
    } catch (e) {
      working = false;
      error.textContent = e instanceof SyntaxError || e instanceof TypeError ? "Could not connect. Please try again." : e.message;
      error.hidden = false;
      refresh();
      el(!el("agreement").hidden && !el("adult").checked ? "adult" : "captcha").focus();
    }
  });
  window.addEventListener("pagehide", () => { form.reset(); el("newCode").value = ""; });
  window.addEventListener("pageshow", event => { if (event.persisted) enter(); });
  switchMode(erase ? "erase" : setup ? "register" : "login");
  refresh();
})();
