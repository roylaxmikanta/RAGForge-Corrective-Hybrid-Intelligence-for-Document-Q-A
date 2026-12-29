const reason = new URLSearchParams(location.search).get("login");
if (reason) {
  const error = document.getElementById("loginError");
  error.textContent = reason === "verify"
    ? "Verify your email on Hugging Face and allow email access, then try again."
    : "Sign-in was interrupted or expired. Please try again.";
  error.hidden = false;
  history.replaceState(null, "", location.pathname);
}
