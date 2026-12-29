"use strict";
(() => {
  const el = id => document.getElementById(id);
  const form = el("authForm"), password = el("password"), submit = el("signIn");
  const image = el("challengeImage"), error = el("loginError");
  const setup = new URLSearchParams(location.hash.slice(1)).get("setup") || "";
  if (location.hash) history.replaceState(null, "", location.pathname);
  let mode, working = false;

  function switchMode(next) {
    if (working) return;
    mode = next;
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
    password.placeholder = login ? "Your password" : "At least 15 characters";
    submit.textContent = login ? "Sign in" : recover ? "Reset password" : "Create account";
    error.hidden = true;
  }

  function refresh() {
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
    } catch { el("newCode").select(); }
  };
  const enter = () => location.replace(location.pathname);
  el("continueBtn").onclick = enter;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (working || submit.disabled) return;
    working = submit.disabled = true;
    error.hidden = true;
    try {
      const res = await fetch("/auth/" + mode, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ email: el("email").value, password: password.value,
          captcha: el("captcha").value, recovery: el("recovery").value,
          setup: mode === "register" ? setup : "" })
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please try again.");
      form.reset();
      if (!data.recovery) return enter();
      form.hidden = true;
      el("authTitle").textContent = "Save this code";
      el("authSubtitle").textContent = "Store it privately in a password manager. It is shown only once and is the only way to reset your password. We do not send email.";
      el("newCode").value = data.recovery;
      el("saveRecovery").hidden = false;
    } catch (e) {
      working = false;
      error.textContent = e instanceof SyntaxError || e instanceof TypeError ? "Could not connect. Please try again." : e.message;
      error.hidden = false;
      refresh();
      el("captcha").focus();
    }
  });
  window.addEventListener("pagehide", () => { form.reset(); el("newCode").value = ""; });
  window.addEventListener("pageshow", event => { if (event.persisted) enter(); });
  switchMode(setup ? "register" : "login");
  refresh();
})();
