"use strict";
(() => {
  const el = id => document.getElementById(id);
  const form = el("authForm"), password = el("password"), submit = el("signIn");
  const image = el("challengeImage"), error = el("loginError");
  let setup = new URLSearchParams(location.hash.slice(1)).get("setup") || "";
  if (location.hash) history.replaceState(null, "", location.pathname);
  let mode, working = false;

  const erase = location.pathname === "/delete-account";
  const agreement = ["adult", "terms", "processing"];
  function consent(show) {
    // Keep all three panels in the sizing grid, but expose only the active controls.
    el("agreement").inert = !show;
    el("recoveryBox").inert = show || mode !== "recover";
    el("loginHelp").inert = show || mode !== "login";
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

  function reveal(show) {
    password.type = show ? "text" : "password";
    el("revealPassword").setAttribute("aria-label", show ? "Hide password" : "Show password");
    el("revealPassword").textContent = show ? "Hide" : "Show";
  }
  el("revealPassword").onclick = () => reveal(password.type === "password");

  function switchMode(next) {
    if (working || mode === next) return;
    mode = next;
    reveal(false);
    el("authModes").hidden = erase || !!setup;
    el("modeDetails").hidden = erase;
    consent(mode === "register");
    const login = mode === "login", recover = mode === "recover";
    el("loginTab").setAttribute("aria-pressed", login);
    el("registerTab").setAttribute("aria-pressed", mode === "register");
    el("authTitle").textContent = login ? "Welcome back" : recover ? "Reset password" : setup ? "Restore your chats" : "Create account";
    el("authSubtitle").textContent = login ? "Use your RAGForge email and password."
      : recover ? "Use your saved code to set a new password."
      : setup ? "Enter your original email and choose a new RAGForge password."
      : "One sign-in for web and mobile.";
    el("passwordLabel").textContent = login ? "Password" : recover ? "New password" : "Choose a password";
    el("recoverLink").hidden = !login;
    el("recovery").required = recover;
    el("recovery").disabled = !recover;
    el("recovery").value = password.value = "";
    password.autocomplete = login ? "current-password" : "new-password";
    password.minLength = login ? 1 : 15;
    password.placeholder = login ? "" : "At least 15 characters";
    submit.textContent = login ? "Sign in" : recover ? "Reset password" : setup ? "Set password and restore chats" : "Create account";
    if (!erase && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      for (const id of ["authTitle", "authSubtitle", "modeDetails"]) {
        el(id).animate([{opacity:0.5}, {opacity:1}], {duration:150});
      }
    }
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
  el("firstVisit").onclick = () => { switchMode("register"); el("email").focus(); };
  el("registerTab").onclick = () => switchMode("register");
  el("loginTab").onclick = () => switchMode("login");
  el("recoverLink").onclick = () => { switchMode("recover"); el(el("email").value ? "password" : "email").focus(); };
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
    reveal(false);
    let retryField = "captcha";
    working = submit.disabled = true;
    error.hidden = true;
    try {
      const res = await fetch("/auth/" + mode, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ email: el("email").value, password: password.value,
          captcha: el("captcha").value, recovery: erase ? password.value : mode === "recover" ? el("recovery").value : "",
          adult: el("adult").checked, terms: el("terms").checked,
          processing: el("processing").checked, confirm_delete: el("confirmDelete").checked,
          setup: mode === "register" ? setup : "" })
      });
      const data = await res.json();
      if (res.status === 428) consent(true);
      if (res.status === 409 && setup) {
        // A used first-login link must never reset an existing password.
        setup = "";
        working = false;
        switchMode("login");
        retryField = "password";
        throw new Error("Already set up. Sign in with your RAGForge password.");
      }
      if (res.status === 401 && mode === "login") {
        retryField = "password";
        throw new Error("Check your RAGForge email and password. Enter the new digits to retry.");
      }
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
      const review = !el("agreement").inert && agreement.find(id => !el(id).checked);
      const target = el(review || retryField);
      target.focus();
      if (target === password) target.select();
    }
  });
  window.addEventListener("pagehide", () => { form.reset(); el("newCode").value = ""; });
  window.addEventListener("pageshow", event => { if (event.persisted) enter(); });
  switchMode(erase ? "erase" : setup ? "register" : "login");
  refresh();
})();
