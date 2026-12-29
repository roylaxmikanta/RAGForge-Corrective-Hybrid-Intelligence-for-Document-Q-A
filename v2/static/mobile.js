"use strict";
(() => {
  document.title = "RAGForge Mobile";
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/mobile-sw.js", { scope: "/mobile" }).catch(() => {});
  }
  const action = document.createElement("button");
  action.type = "button";
  action.className = "install";
  action.textContent = "Install app";
  const help = document.createElement("dialog");
  help.innerHTML = '<h2>Install RAGForge</h2><p><b>Android</b> · In Chrome, open ⋮ and choose Add to Home screen or Install app.</p><p><b>iPhone</b> · In Safari, tap Share, then Add to Home Screen. Choose Open as Web App if prompted.</p><button type="button">Done</button>';
  document.body.append(help);
  help.querySelector("button").onclick = () => help.close();
  let prompt;
  window.addEventListener("beforeinstallprompt", event => {
    event.preventDefault();
    prompt = event;
  });
  action.onclick = async () => {
    if (!prompt) return help.showModal();
    await prompt.prompt();
    prompt = null;
  };
  const installed = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  window.addEventListener("appinstalled", () => action.remove());
  const card = document.querySelector(".login-card");
  if (card) {
    card.querySelector("h1").textContent = "Ask by voice.";
    card.querySelector("p").textContent = "Bring a PDF, ask a question and listen to the answer. Your chats follow you across devices.";
    if (!installed) card.querySelector(".logo").append(action);
    return;
  }
  const nav = document.createElement("nav");
  nav.setAttribute("aria-label", "Mobile workspace");
  nav.className = "mobile-dock";
  nav.innerHTML = '<button data-target="expandBtn">Chats</button><button data-target="newChatBtn">＋ New</button><button data-target="attachBtn">Add PDF</button>';
  if (!installed) nav.append(action);
  nav.querySelectorAll("[data-target]").forEach(button => {
    button.onclick = () => document.getElementById(button.dataset.target).click();
  });
  const main = document.getElementById("main");
  main.append(nav);
  document.querySelector(".empty-state h1").textContent = "Talk to your PDFs";
  document.querySelector(".empty-sub").textContent = "Add a document, then tap the microphone.";
  document.querySelector(".ed-icon").innerHTML = '<svg width="40" height="44" viewBox="0 0 40 44" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M24 3H8a3 3 0 0 0-3 3v32a3 3 0 0 0 3 3h24a3 3 0 0 0 3-3V14L24 3Zm0 0v11h11M14 27h12m-6-6v12"/></svg>';
})();
