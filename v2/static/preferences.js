"use strict";
(() => {
  const toggle = document.querySelector(".menu-toggle");
  if (toggle) {
    const nav = document.getElementById("pageNav");
    const footer = document.querySelector(".auth-footer");
    if (footer) {
      const narrow = matchMedia("(max-width: 780px)");
      const order = () => {
        if (narrow.matches) document.getElementById("authTitle").before(nav);
        else footer.prepend(nav);
      };
      narrow.addEventListener("change", order);
      order();
    }
    const openMenu = open => {
      nav.classList.toggle("menu-open", open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.textContent = open ? "Close" : "Menu";
    };
    toggle.addEventListener("click", () => openMenu(!nav.classList.contains("menu-open")));
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && nav.classList.contains("menu-open")) {
        openMenu(false);
        toggle.focus();
      }
    });
    document.addEventListener("click", e => {
      if (!nav.contains(e.target) && !toggle.contains(e.target)) openMenu(false);
    });
  }
  const key = "rf_storage_v1";
  let choice = "";
  function clearLayout() {
    for (const name of ["rf2_settings", "rf2_theme"]) {
      try { localStorage.removeItem(name); } catch {}
    }
  }
  try { choice = localStorage.getItem(key) || ""; } catch {}
  if (choice !== "remember") clearLayout();
  window.rfPreferences = {
    enabled: () => choice === "remember",
    clear: () => { clearLayout(); choice = "essential"; try {localStorage.setItem(key, choice);} catch {} }
  };
  const panel = document.createElement("section");
  panel.className = "storage-notice";
  panel.setAttribute("aria-labelledby", "storageTitle");
  panel.innerHTML = '<div><h2 id="storageTitle">Cookies and device storage</h2><p>We need cookies for sign-in and CAPTCHA. Saving your theme and sidebar on this device is optional. <a href="/cookies" target="_blank" rel="noopener">Cookie policy</a></p></div><div class="storage-actions"><button type="button" value="essential">Essential only</button><button type="button" value="remember">Save preferences</button></div>';
  const message = document.createElement("div");
  message.setAttribute("role", "status");
  message.className = "choice-feedback";
  document.body.append(message);
  let timer;
  let trigger;
  const buttons = [...panel.querySelectorAll("button")];
  function display(open) {
    panel.hidden = !open;
    document.body.classList.toggle("storage-open", open);
    for (const btn of buttons) btn.setAttribute("aria-pressed", String(btn.value === choice));
    if (open && trigger) buttons[0].focus();
  }
  panel.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button) return;
    choice = button.value;
    try {
      localStorage.setItem(key, choice);
      message.textContent = choice === "remember" ? "Device preferences enabled." : "Only essential storage is enabled.";
    } catch { message.textContent = "Browser storage is unavailable. This choice applies to this page only."; }
    clearTimeout(timer);
    timer = setTimeout(() => { message.textContent = ""; }, 3000);
    if (choice === "essential") clearLayout();
    window.dispatchEvent(new Event("storagechoice"));
    display(false);
    if (trigger) trigger.focus();
    else document.querySelector("#email, #newChatBtn, .policies header a")?.focus({preventScroll:true});
  });
  window.addEventListener("storage", e => {
    if (e.key !== key && e.key !== null) return;
    choice = e.newValue || "";
    if (choice !== "remember") clearLayout();
    display(!choice);
  });
  document.querySelectorAll("[data-storage]").forEach(el => {
    el.addEventListener("click", () => {
      const dialog = el.closest("dialog");
      if (dialog) dialog.close();
      if (dialog && matchMedia("(max-width: 820px)").matches) document.getElementById("collapseBtn").click();
      trigger = dialog ? document.getElementById(matchMedia("(max-width: 820px)").matches ? "expandBtn" : "openPrivacy") : el;
      display(true);
      panel.scrollIntoView({block:"nearest"});
    });
  });
  panel.addEventListener("keydown", e => {
    if (e.key === "Escape" && trigger) { display(false); trigger.focus(); }
  });
  document.body.prepend(panel);
  display(!["essential","remember"].includes(choice));
  if (document.getElementById("app")) {
    const resize = () => document.body.style.setProperty("--notice-height", panel.offsetHeight + "px");
    new ResizeObserver(resize).observe(panel);
    resize();
  }
})();
