"use strict";

/* ============================================================
   RAGForge v2 frontend — chat starts on document upload.
   Backend endpoints:
     POST   /chats/{id}/documents            (multipart files)
     DELETE /chats/{id}/documents/{doc_id}
     DELETE /chats/{id}
     POST   /chats/{id}/ask                  (SSE: status|token|result|done|error)
     GET    /api/status
   ============================================================ */

const LS = { settings: "rf2_settings", theme: "rf2_theme" };
const uid = () => "sess_" + crypto.randomUUID();
const mobile = matchMedia("(max-width: 820px)");
let csrf = "";

let chats = [];
let currentId = null;
let settings = load(LS.settings, { sidebarSide: "left", collapsed: mobile.matches, sidebarWidth: 260 });
if (mobile.matches) settings.collapsed = true;
let theme = load(LS.theme, "dark");
let busy = false, editingId = null, menuChatId = null, pendingConfirm = null, searchActive = false;
let currentAbort = null;

function load(k, fb) { if (!window.rfPreferences.enabled()) return fb; try { return JSON.parse(localStorage.getItem(k)) ?? fb; } catch { return fb; } }
function save(k, v) { if (window.rfPreferences.enabled()) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} } }
function isBlank(c) { return c && !c.messages.length && !(c.documents || []).length; }
function hasReadyDoc(c) { return !!(c && (c.documents || []).some((d) => d.status === "ready")); }

function persist() { save(LS.settings, settings); }

async function api(path, options = {}) {
  const headers = { ...options.headers, "X-CSRF-Token": csrf };
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401 || response.status === 403) {
    app.classList.add("hidden");
    location.replace(location.pathname);
    throw new Error("Please sign in again.");
  }
  return response;
}
async function patchChat(id, changes) {
  try {
    const response = await api("chats/" + id, { method: "PATCH",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) });
    if (response.ok) { toast(changes.message_id ? "Feedback saved." : "Changes saved."); return; }
  } catch {}
  toast("Could not save changes. Refresh to retry.");
}
function newChatObj() {
  const t = Date.now();
  return { id: uid(), title: "New chat", createdAt: t, updatedAt: t, pinned: false,
           documents: [], messages: [], status: "empty" };
}

function currentChat() { return chats.find((c) => c.id === currentId) || null; }

/* ---------------- DOM ---------------- */
const $ = (id) => document.getElementById(id);
const app = $("app"), main = $("main");
const messagesEl = $("messages"), emptyState = $("emptyState"), emptyDrop = $("emptyDrop"), chatScroll = $("chatScroll");
const chatForm = $("chatForm"), chatInput = $("chatInput"), sendBtn = $("sendBtn"), statusLine = $("statusLine");
const chatListEl = $("chatList"), sbChats = $("sbChats"), fileInput = $("fileInput"), dropOverlay = $("dropOverlay");
const kbChip = $("kbChip"), modelName = $("modelName"), modelChip = $("modelChip");
const topbarTitle = $("topbarTitle"), tbChatName = $("tbChatName"), docChip = $("docChip"), docPopover = $("docPopover");
const inspectorPanel = $("inspectorPanel"), inspectorBody = $("inspectorBody"), overlay = $("overlay");
const searchRow = $("searchRow"), searchInput = $("searchInput"), searchLabel = $("searchLabel"), searchClear = $("searchClear");
const ctxMenu = $("ctxMenu"), modal = $("modal"), sbResizer = $("sbResizer");

/* ---------------- Markdown ---------------- */
function escapeHtml(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function inlineMd(t) {
  let s = escapeHtml(t);
  s = s.replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`);
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  return s;
}
function renderMarkdown(src) {
  const lines = String(src || "").split("\n"); let html = "", i = 0, lt = null;
  const close = () => { if (lt) { html += `</${lt}>`; lt = null; } };
  while (i < lines.length) {
    const line = lines[i];
    if (/^```/.test(line)) { close(); const code = []; i++; while (i < lines.length && !/^```/.test(lines[i])) { code.push(lines[i]); i++; } i++; html += `<pre><code>${escapeHtml(code.join("\n"))}</code></pre>`; continue; }
    const h = line.match(/^(#{1,3})\s+(.*)$/); if (h) { close(); html += `<h${h[1].length}>${inlineMd(h[2])}</h${h[1].length}>`; i++; continue; }
    if (/^>\s?/.test(line)) { close(); html += `<blockquote>${inlineMd(line.replace(/^>\s?/, ""))}</blockquote>`; i++; continue; }
    if (/^\s*[-*]\s+/.test(line)) { if (lt !== "ul") { close(); html += "<ul>"; lt = "ul"; } html += `<li>${inlineMd(line.replace(/^\s*[-*]\s+/, ""))}</li>`; i++; continue; }
    if (/^\s*\d+\.\s+/.test(line)) { if (lt !== "ol") { close(); html += "<ol>"; lt = "ol"; } html += `<li>${inlineMd(line.replace(/^\s*\d+\.\s+/, ""))}</li>`; i++; continue; }
    if (line.trim() === "") { close(); i++; continue; }
    close(); html += `<p>${inlineMd(line)}</p>`; i++;
  }
  close(); return html;
}
function fmtSize(b) { if (b == null) return ""; const u = ["B", "KB", "MB", "GB"]; let n = b, k = 0; while (n >= 1024 && k < u.length - 1) { n /= 1024; k++; } return `${n.toFixed(n < 10 && k > 0 ? 1 : 0)} ${u[k]}`; }

/* ---------------- Icons ---------------- */
const ICONS = {
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>',
  speaker: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>',
  up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg>',
  down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>',
  regen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></svg>',
};

/* ---------------- Read aloud ---------------- */

function stripMd(t) { return String(t || "").replace(/```[\s\S]*?```/g, " code ").replace(/`([^`]+)`/g, "$1").replace(/!\[[^\]]*\]\([^)]+\)/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/[#>*_~]/g, "").replace(/\s+/g, " ").trim(); }
/* ---------------- Sidebar resize ---------------- */
const MIN_SB = 220, MAX_SB = 480, DEF_SB = 260;
let sbDrag = null;
function clampW(w) { return Math.min(MAX_SB, Math.max(MIN_SB, w)); }
function initResizer() {
  sbResizer.addEventListener("pointerdown", (e) => { if (window.innerWidth < 768) return; e.preventDefault(); sbDrag = { startX: e.clientX, startW: settings.sidebarWidth || DEF_SB }; sbResizer.classList.add("dragging"); document.body.classList.add("resizing"); try { sbResizer.setPointerCapture(e.pointerId); } catch {} });
  sbResizer.addEventListener("pointermove", (e) => { if (!sbDrag) return; const dx = e.clientX - sbDrag.startX; const delta = settings.sidebarSide === "right" ? -dx : dx; settings.sidebarWidth = clampW(sbDrag.startW + delta); app.style.setProperty("--sb-width", settings.sidebarWidth + "px"); });
  const end = (e) => { if (!sbDrag) return; sbDrag = null; sbResizer.classList.remove("dragging"); document.body.classList.remove("resizing"); try { sbResizer.releasePointerCapture(e.pointerId); } catch {} persist(); };
  sbResizer.addEventListener("pointerup", end); sbResizer.addEventListener("pointercancel", end);
  sbResizer.addEventListener("dblclick", () => { settings.sidebarWidth = DEF_SB; applyLayout(); persist(); });
}

/* ---------------- Inline search ---------------- */
function activateSearch() { searchActive = true; searchRow.classList.add("active"); searchInput.classList.remove("hidden"); searchLabel.classList.add("hidden"); searchClear.classList.toggle("hidden", !searchInput.value.length); searchInput.focus(); }
function deactivateSearch() { if (searchInput.value.trim()) return; searchActive = false; searchRow.classList.remove("active"); searchInput.classList.add("hidden"); searchLabel.classList.remove("hidden"); searchClear.classList.add("hidden"); }
searchRow.addEventListener("click", (e) => { if (e.target.closest("#searchClear")) return; if (!searchActive) activateSearch(); });
searchInput.addEventListener("input", () => { searchClear.classList.toggle("hidden", !searchInput.value.length); renderChats(); });
searchClear.addEventListener("click", (e) => { e.stopPropagation(); searchInput.value = ""; searchClear.classList.add("hidden"); renderChats(); searchInput.focus(); });
searchInput.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); searchInput.value = ""; renderChats(); deactivateSearch(); searchLabel.focus(); } });
document.addEventListener("click", (e) => { if (searchActive && !searchRow.contains(e.target)) deactivateSearch(); });

/* ---------------- Chat list ---------------- */
function chatMatches(c, f) { if (!f) return true; if (c.title.toLowerCase().includes(f)) return true; return c.messages.some((m) => (m.content || "").toLowerCase().includes(f)); }
function setText(el, value) {
  const text = String(value ?? "");
  if (el.textContent !== text) el.textContent = text;
}
function node(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text != null) el.textContent = text;
  return el;
}
// Only move rows whose position changed. Reuse the rest, including focus and listeners.
function syncRows(parent, rows) {
  const wanted = new Set(rows);
  for (const child of [...parent.children]) if (!wanted.has(child)) child.remove();
  rows.forEach((row, i) => {
    if (parent.children[i] !== row) parent.insertBefore(row, parent.children[i] || null);
  });
}
const chatRows = new WeakMap();
const pinnedLabel = node("div", "chat-group-label", "Pinned");
const chatsLabel = node("div", "chat-group-label", "Chats");
const noChats = node("div", "chat-empty");
function renderChats() {
  const f = searchInput.value.trim().toLowerCase();
  const real = chats.filter(c => !isBlank(c));
  const matches = real.filter(c => chatMatches(c, f)).sort((a,b) =>
    Number(!!b.pinned) - Number(!!a.pinned) || (b.updatedAt || b.createdAt) - (a.updatedAt || a.createdAt));
  const rows = [];
  if (matches[0]?.pinned) rows.push(pinnedLabel);
  matches.forEach((c, i) => {
    if (!c.pinned && matches[i-1]?.pinned) rows.push(chatsLabel);
    let row = chatRows.get(c);
    if (!row) {
      row = node("div", "chat-item");
      row.dataset.id = c.id;
      const title = node("button", "ci-title");
      title.onclick = () => selectChat(c.id);
      const more = node("button", "ci-menu-btn", "⋯");
      more.title = "More";
      more.onclick = e => { e.stopPropagation(); openChatMenu(c.id, more); };
      row.append(title, node("span", "ci-badge"), more);
      chatRows.set(c, row);
    }
    const [title, count, more] = row.children;
    const docs = (c.documents || []).filter(d => d.status === "ready");
    row.classList.toggle("active", currentId === c.id);
    title.setAttribute("aria-current", String(currentId === c.id));
    title.hidden = editingId === c.id;
    if (!title.hidden) row.querySelector("input")?.remove();
    setText(title, c.title + (c.status === "indexing" ? " (indexing)" : ""));
    count.hidden = !docs.length;
    setText(count, docs.length + " PDF" + (docs.length === 1 ? "" : "s"));
    count.title = docs.map(d => d.name).join(", ");
    more.setAttribute("aria-label", "Options for " + c.title);
    rows.push(row);
  });
  if (!rows.length) {
    setText(noChats, real.length ? "No matches" : "No conversations yet");
    rows.push(noChats);
  }
  syncRows(chatListEl, rows);
  if (editingId) mountRenameInput(editingId);
  renderTopbar();
}
function selectChat(id) {
  closeChatMenu(); hideMobileSidebar();
  if (id === currentId) return;
  pendingRetry = null; setStatus(""); cancelVoice(); abortStream(); stopSpeech();
  currentId = id; persist(); renderChats(); renderMessages();
}
function hideMobileSidebar() {
  if (mobile.matches) { settings.collapsed = true; applyLayout(); $("expandBtn").focus(); }
}

/* ---------------- New chat (blank, not saved until a doc arrives) ---------------- */
function newChat() {
  pendingRetry = null; setStatus("");
  cancelVoice();
  hideMobileSidebar();
  abortStream(); stopSpeech();
  const blank = chats.find(isBlank);
  if (blank) { currentId = blank.id; persist(); renderChats(); renderMessages(); scrollChatsTop(); chatInput.focus(); return; }
  const c = newChatObj(); chats.unshift(c); currentId = c.id; persist(); renderChats(); renderMessages(); scrollChatsTop();
}

/* ---------------- Rename ---------------- */
function mountRenameInput(id) {
  const el = chatRows.get(chats.find(x => x.id === id)); if (!el || el.querySelector("input")) return;
  const c = chats.find((x) => x.id === id);
  const input = document.createElement("input"); input.className = "ci-title-input"; input.maxLength = 255; input.value = c.title; el.append(input); input.focus(); input.select();
  const commit = () => {
    if (editingId !== id) return; // Enter and Escape can also fire blur during the redraw.
    c.title = input.value.trim() || "New chat"; editingId = null; patchChat(id, { title: c.title }); renderChats();
  };
  input.addEventListener("click", (e) => e.stopPropagation());
  input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); commit(); } else if (e.key === "Escape") { editingId = null; renderChats(); } });
  input.addEventListener("blur", commit);
}

/* ---------------- Menus / modal ---------------- */
function positionMenu(menu, a) { const r = a.getBoundingClientRect(); const mw = menu.offsetWidth, mh = menu.offsetHeight; let left = r.right - mw, top = r.bottom + 6; if (left < 8) left = 8; if (left + mw > innerWidth - 8) left = innerWidth - mw - 8; if (top + mh > innerHeight - 8) top = r.top - mh - 6; if (top < 8) top = 8; menu.style.left = left + "px"; menu.style.top = top + "px"; }
let menuTrigger;
function openChatMenu(id, a) { menuTrigger = a; menuChatId = id; const c = chats.find((x) => x.id === id); ctxMenu.querySelector('[data-act="pin"]').querySelector("span").textContent = c.pinned ? "Unpin" : "Pin"; ctxMenu.classList.remove("hidden"); positionMenu(ctxMenu, a); ctxMenu.querySelector("button").focus(); setTimeout(() => document.addEventListener("click", outsideChatMenu), 0); }
function outsideChatMenu(e) { if (!ctxMenu.contains(e.target)) closeChatMenu(); }
function closeChatMenu() { if (ctxMenu.contains(document.activeElement)) menuTrigger?.focus(); ctxMenu.classList.add("hidden"); menuChatId = null; document.removeEventListener("click", outsideChatMenu); }
ctxMenu.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; const act = b.dataset.act, id = menuChatId; closeChatMenu(); if (act === "pin") pinChat(id); else if (act === "rename") { editingId = id; renderChats(); } else if (act === "delete") askDeleteChat(id); });
function pinChat(id) { const c = chats.find((x) => x.id === id); if (c) { c.pinned = !c.pinned; patchChat(id, { pinned: c.pinned }); renderChats(); } }

function showModal(title, msg, fn) { modal.querySelector("h3").textContent = title; modal.querySelector("p").textContent = msg; pendingConfirm = fn; modal.showModal(); $("modalCancel").focus(); }
function closeModal() { modal.close(); pendingConfirm = null; }
function askDeleteChat(id) { showModal("Delete this chat?", "This removes the conversation, saved excerpts and documents from your account.", () => deleteChat(id)); }
function askDeleteDoc(chatId, doc) { showModal("Delete document?", `Delete ${doc.name}? Earlier messages and citations remain. Delete the chat to remove them too.`, () => deleteDoc(chatId, doc)); }

async function deleteChat(id) {
  try { if (!(await api(`chats/${id}`, { method: "DELETE" })).ok) throw new Error(); }
  catch { toast("Could not delete this chat. Try again."); return; }
  chats = chats.filter((c) => c.id !== id);
  toast("Chat deleted.");
  if (currentId === id) { const next = chats.find((c) => !isBlank(c)) || null; if (next) currentId = next.id; else { const c = newChatObj(); chats = [c]; currentId = c.id; } }
  persist(); renderChats(); renderMessages(); refreshStatus();
}
async function deleteDoc(chatId, doc) {
  const c = chats.find((x) => x.id === chatId); if (!c) return;
  try { if (doc.doc_id && !(await api(`chats/${chatId}/documents/${doc.doc_id}`, { method: "DELETE" })).ok) throw new Error(); }
  catch { toast("Could not delete this document. Try again."); return; }
  toast("Document removed. Existing messages and sources remain.");
  c.documents = c.documents.filter((d) => d !== doc);
  if (!c.documents.length) { c.status = "empty"; setStatus("Upload a PDF to continue"); }
  persist(); renderChats(); renderMessages(); refreshStatus();
  if (!docPopover.classList.contains("hidden")) renderPopover();
}

/* ---------------- Upload (into the active chat; new chat only from blank state) ---------------- */
async function uploadFiles(files) {
  const arr = Array.from(files || []).filter((f) => f.name.toLowerCase().endsWith(".pdf"));
  if (arr.length > 10 || arr.reduce((total,file) => total + file.size, 0) > 25 * 1024 * 1024) { setStatus("Choose up to 10 PDFs totaling less than 25 MiB."); return; }
  if (!arr.length || arr.length !== Array.from(files || []).length) { setStatus("Select PDF files only."); return; }
  abortStream(); stopSpeech();

  // Use the active chat; create one only if there is no active chat yet.
  let chat = currentChat();
  if (!chat) { chat = newChatObj(); chats.unshift(chat); currentId = chat.id; }
  if (!chat.title || chat.title === "New chat") chat.title = arr[0].name.replace(/\.pdf$/i, "");

  // capture the target chat id so a mid-upload switch can't redirect it
  const chatId = chat.id;

  // duplicate-name toast (still allowed, distinct doc_id)
  const existing = new Set(chat.documents.filter((d) => d.status === "ready").map((d) => d.name));
  arr.forEach((f) => { if (existing.has(f.name)) toast(`${f.name} was already in this chat, added again`); });

  const placeholders = arr.map((f) => ({ doc_id: "tmp_" + uid(), name: f.name, size: f.size, pages: 0, status: "pending" }));
  chat.documents.push(...placeholders);
  chat.status = "indexing";
  chat.updatedAt = Date.now();
  persist(); renderChats(); renderMessages(); scrollChatsTop(); setStatus(`Indexing ${arr[0].name}...`);

  const fd = new FormData(); arr.forEach((f) => fd.append("files", f));
  const target = chats.find((c) => c.id === chatId); // re-resolve by captured id
  try {
    const r = await api(`chats/${chatId}/documents`, { method: "POST", body: fd });
    if (!r.ok) throw new Error(r.status === 413 ? "Upload up to 25 MiB at once." : r.status === 429 ? "Please wait a minute before uploading more." : "Check the PDFs and try again.");
    const data = await r.json();
    const metas = (data.documents || []).map((m) => ({ doc_id: m.doc_id, name: m.file_name, size: m.size, pages: m.pages, status: m.status, message: m.message }));
    target.documents = target.documents.filter((d) => !placeholders.includes(d)).concat(metas);
    const failed = metas.some((m) => m.status === "error");
    target.status = failed ? "error" : "ready";
    target.updatedAt = Date.now();
    if (failed) {
      const retry = arr.filter((file, i) => metas[i]?.status === "error");
      const problem = metas.find(m => m.status === "error");
      target.documents = target.documents.filter(d => d.status !== "error");
      showRetry(chatId, retry, problem.message || "Some files could not be read.");
    }
    else if (currentId === chatId) setStatus("PDF upload complete. Ask a question.");
  } catch (err) {
    target.documents = target.documents.filter(d => !placeholders.includes(d));
    target.status = "error";
    showRetry(chatId, arr, "Upload failed. " + err.message);
  } finally {
    persist(); renderChats(); renderMessages(); refreshStatus(); scrollChatsTop();
    if (!docPopover.classList.contains("hidden")) renderPopover();
  }
}

/* ---------------- Top bar + popover ---------------- */
function renderTopbar() {
  const c = currentChat();
  setText(tbChatName, c && c.title !== "New chat" ? c.title : "");
  const n = (c?.documents || []).filter(d => d.status === "ready").length;
  const indexing = c?.status === "indexing";
  setText(docChip, indexing ? "Indexing…" : n ? n + (n > 1 ? " documents" : " document") : "Add a PDF");
  docChip.classList.toggle("has-docs", indexing || n > 0);
}
const docRows = new WeakMap();
const addPdf = node("button", "pp-add", "+ Add document");
addPdf.id = "ppAdd";
addPdf.onclick = () => { closePopover(); fileInput.click(); };
const docHeading = node("h4", "", "Documents in this chat");
const noDocs = node("div", "pp-empty", "No documents yet. Upload a PDF to start.");
function renderPopover() {
  const c = currentChat(), docs = c?.documents || [];
  const rows = docs.map(d => {
    if (docRows.has(d)) return docRows.get(d);
    const sub = d.status === "pending" ? "Indexing…" : [fmtSize(d.size), d.pages ? d.pages + (d.pages === 1 ? " page" : " pages") : ""].filter(Boolean).join(" · ");
    const row = node("div", "pp-item"), meta = node("div", "pp-meta");
    meta.append(node("div", "pp-name", d.name), node("div", "pp-sub", sub));
    const remove = node("button", "pp-del", "✕");
    remove.setAttribute("aria-label", "Remove " + d.name);
    remove.disabled = d.status === "pending";
    remove.onclick = () => askDeleteDoc(c.id, d);
    row.append(meta, remove);
    docRows.set(d, row);
    return row;
  });
  syncRows(docPopover, [docHeading, ...(rows.length ? rows : [noDocs]), addPdf]);
}
function openPopover() { renderPopover(); docPopover.classList.remove("hidden"); docChip.classList.add("open"); const r = docChip.getBoundingClientRect(); const w = docPopover.offsetWidth, h = docPopover.offsetHeight; let left = r.left, top = r.bottom + 8; if (left + w > innerWidth - 8) left = innerWidth - w - 8; if (left < 8) left = 8; if (top + h > innerHeight - 8) top = r.top - h - 8; docPopover.style.left = left + "px"; docPopover.style.top = top + "px"; docPopover.querySelector("button")?.focus(); setTimeout(() => document.addEventListener("click", outsidePopover), 0); }
function outsidePopover(e) { if (!docPopover.contains(e.target) && e.target !== docChip) closePopover(); }
function closePopover() { docPopover.classList.add("hidden"); docChip.classList.remove("open"); document.removeEventListener("click", outsidePopover); }

/* ---------------- Drag & drop on chat area ---------------- */
let dragDepth = 0;
function hasFiles(e) { return e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files"); }
main.addEventListener("dragenter", (e) => { if (hasFiles(e)) { e.preventDefault(); dragDepth++; dropOverlay.classList.add("show"); } });
main.addEventListener("dragover", (e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } });
main.addEventListener("dragleave", () => { dragDepth--; if (dragDepth <= 0) { dragDepth = 0; dropOverlay.classList.remove("show"); } });
main.addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; dropOverlay.classList.remove("show"); if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files); });
emptyDrop.addEventListener("click", () => fileInput.click());

/* ---------------- Composer / messages ---------------- */
function updateComposer() {
  const c = currentChat();
  const ready = hasReadyDoc(c);
  const indexing = c && c.status === "indexing";
  const blocked = busy || !ready || indexing;
  chatInput.disabled = sendBtn.disabled = blocked || !!recording;
  mic.disabled = blocked || (!!recording && recording.recorder?.state !== "recording");
  chatInput.placeholder = !ready ? "Upload a document to start asking questions" : "Ask a question about your PDF";
}
let visibleChat = null;
function nearEnd() {
  return chatScroll.scrollHeight - chatScroll.clientHeight - chatScroll.scrollTop < 60;
}
function renderMessages() {
  const c = currentChat(), msgs = c?.messages || [];
  const changed = visibleChat !== c;
  const follow = changed || msgs.length > messagesEl.children.length || nearEnd();
  visibleChat = c;
  const ready = hasReadyDoc(c);
  const showEmpty = !msgs.length && !ready && c?.status !== "indexing";
  emptyState.style.display = showEmpty ? "block" : "none";
  main.classList.toggle("is-empty", !ready && !msgs.length);
  // Positions are stable: an answer can be regenerated, but messages never reorder.
  while (messagesEl.children.length > msgs.length) messagesEl.lastElementChild.remove();
  msgs.forEach((m, i) => {
    let row = messagesEl.children[i];
    if (!row || !row.classList.contains(m.role)) {
      const next = node("div", "msg " + m.role);
      if (row) row.replaceWith(next);
      else messagesEl.append(next);
      row = next;
      if (m.role === "user") row.append(node("div", "bubble"));
      else row.append(node("div", "badge"), node("div", "msg-content"));
    }
    if (row.message === m && row.pending === !!m.pending) return;
    row.message = m;
    row.pending = !!m.pending;
    if (m.role === "user") setText(row.firstElementChild, m.content);
    else updateAnswer(row, m, i);
  });
  updateComposer();
  if (msgs.length && follow) chatScroll.scrollTop = chatScroll.scrollHeight;
}
function updateAnswer(row, m, idx) {
  const [badge, content] = row.children;
  row.setAttribute("aria-busy", String(!!m.pending));
  // Preserve the previous answer, source positions and buttons during regeneration.
  if (m.pending && m.updating && row.querySelector(".msg-actions") && row.dataset.chatId === currentId) {
    setText(badge, "Updating answer…");
    row.querySelectorAll("button").forEach(b => b.disabled = true);
    return;
  }
  row.dataset.chatId = currentId;
  const titles = {summary:"Highlights", follow_up:"Follow-up", general_knowledge:"General knowledge", documents_no_match:"No matching passage"};
  const route = m.route || (m.is_fallback ? "general_knowledge" : "documents");
  badge.hidden = !m.pending && !m.route;
  setText(badge, m.pending ? "Searching your PDF…" : titles[route] || (m.translated ? "Translated answer" : "From your PDF"));
  content.classList.remove("cursor");
  if (m.pending) {
    content.innerHTML = '<div class="typing"><span></span><span></span><span></span></div>';
  } else {
    content.innerHTML = renderMarkdown(m.content);
    if (m.updating) transitionText(content);
  }
  row.querySelector(".sources")?.remove();
  row.querySelector(".msg-actions")?.remove();
  if (m.sources?.length) row.append(buildSources(m.sources));
  if (!m.pending) row.append(buildActions(m, idx));
}
function appendToken(idx, text) {
  const content = messagesEl.children[idx]?.querySelector(".msg-content");
  if (!content) return;
  const follow = nearEnd();
  if (!content.classList.contains("cursor")) {
    content.replaceChildren(document.createTextNode(""));
    content.classList.add("cursor");
  }
  content.firstChild.appendData(text);
  if (follow) chatScroll.scrollTop = chatScroll.scrollHeight;
}
function transitionText(target) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  target.animate([{opacity:0.4},{opacity:1}], {duration:160, easing:"ease-out"});
}
function buildSources(sources) {
  const box = document.createElement("div"); box.className = "sources";
  sources.forEach((s) => {
    const name = String(s.file_name || s.source || "document").split(/[\\/]/).pop().replace(/^temp_/, "");
    const chip = document.createElement("button"); chip.className = "cite-chip"; chip.textContent = `${name} · p.${s.page}`;
    const pop = document.createElement("div"); pop.className = "cite-pop hidden"; pop.innerHTML = `<div class="cp-head">${escapeHtml(name)} · Page ${escapeHtml(s.page)}</div>${escapeHtml(s.content || "")}`;
    chip.setAttribute("aria-expanded", "false");
    pop.tabIndex = 0;
    chip.addEventListener("click", () => chip.setAttribute("aria-expanded", String(!pop.classList.toggle("hidden")))); box.appendChild(chip); box.appendChild(pop);
  }); return box;
}
function buildActions(m, idx) {
  const actions = document.createElement("div"); actions.className = "msg-actions";
  const mk = (cls, svg, title, fn) => { const b = document.createElement("button"); b.className = "msg-icon-btn " + cls; b.title = title; b.setAttribute("aria-label", title); b.innerHTML = svg; b.addEventListener("click", fn); return b; };
  const copyBtn = mk("copy", ICONS.copy, "Copy", async () => {
    try { await navigator.clipboard.writeText(m.content || ""); toast("Answer copied."); }
    catch { toast("Copy unavailable. Select the answer and copy it manually."); return; }
     copyBtn.innerHTML = ICONS.check; copyBtn.classList.add("done"); setTimeout(() => { copyBtn.innerHTML = ICONS.copy; copyBtn.classList.remove("done"); }, 1500); });
  const speakBtn = mk("speak", ICONS.speaker, "Read aloud", () => toggleSpeech(m, speakBtn));
  const upBtn = mk("thumbs up", ICONS.up, "Good response", () => { m.feedback = m.feedback === "up" ? null : "up"; patchChat(currentId, { message_id: m.id, feedback: m.feedback }); refreshFeedback(m, actions); });
  const downBtn = mk("thumbs down", ICONS.down, "Bad response", () => { m.feedback = m.feedback === "down" ? null : "down"; patchChat(currentId, { message_id: m.id, feedback: m.feedback }); refreshFeedback(m, actions); });
  const regenBtn = mk("regen", ICONS.regen, "Regenerate", () => regenerate(idx));
  actions.append(copyBtn, speakBtn, upBtn, downBtn, regenBtn); refreshFeedback(m, actions); return actions;
}
function refreshFeedback(m, a) {
  for (const kind of ["up", "down"]) {
    const button = a.querySelector("." + kind);
    button.classList.toggle("active", m.feedback === kind);
    button.setAttribute("aria-pressed", String(m.feedback === kind));
  }
}

/* ---------------- Ask (streaming) ---------------- */
function abortStream() { if (currentAbort) { try { currentAbort.abort(); } catch {} currentAbort = null; } }
async function streamAsk(chatId, question, regenerate_id, replyLanguage, onEvent) {
  const res = await api(`chats/${chatId}/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, regenerate_id, language: replyLanguage }), signal: currentAbort.signal });
  if (!res.ok || !res.body) throw new Error(res.status === 429 ? "Question limit reached. Try again in a minute." : "Could not answer. Check your connection and retry.");
  const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
  while (true) { const { done, value } = await reader.read(); if (done) break; buf += dec.decode(value, { stream: true }); let i; while ((i = buf.indexOf("\n\n")) >= 0) { const f = buf.slice(0, i); buf = buf.slice(i + 2); const line = f.split("\n").find((l) => l.startsWith("data:")); if (line) { try { onEvent(JSON.parse(line.slice(5).trim())); } catch {} } } }
}
function setBusy(s) { busy = s; updateComposer(); }
function setStatus(t) { statusLine.textContent = t || ""; }

let toastTimer = null;
function toast(msg) {
  let el = document.getElementById("rfToast");
  if (!el) { el = document.createElement("div"); el.id = "rfToast"; el.setAttribute("role", "status"); el.className = "toast"; document.body.appendChild(el); }
  el.textContent = msg; el.classList.add("show");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}
let pendingRetry = null;
function showRetry(chatId, files, msg) {
  if (chatId !== currentId) { toast("An upload in another chat failed. Open it and upload the PDF again."); return; }
  pendingRetry = { chatId, files };
  statusLine.innerHTML = `${escapeHtml(msg)} <button type="button" class="retry-btn" id="retryBtn">Retry</button>`;
  $("retryBtn").addEventListener("click", () => { const r = pendingRetry; pendingRetry = null; setStatus(""); if (r?.chatId === currentId) uploadFiles(r.files); else setStatus("Select the original chat and upload again."); });
}
function scrollChatsTop() { if (sbChats) sbChats.scrollTop = 0; }

async function runAssistant(chat, userText, idx = chat.messages.length) {
  const previous = chat.messages[idx];
  const oldId = previous?.id;
  const replyLanguage = oldId ? chat.messages[idx].requested_language : (language.value === "auto" ? detectedLanguage : language.value);
  const readReply = !oldId && !!detectedLanguage;
  detectedLanguage = null;
  const asst = { id: uid(), role: "assistant", content: "", sources: [], route: undefined, confidence: null, debug: null, pending: true };
  asst.updating = !!previous;
  chat.messages[idx] = asst; setBusy(true); renderMessages();
  const myAbort = new AbortController();
  currentAbort = myAbort;
  try {
    await streamAsk(chat.id, userText, oldId, replyLanguage, (ev) => {
      if (myAbort.signal.aborted || chat.id !== currentId) return;
      if (ev.id) asst.id = ev.id;
      if (ev.type === "status") setStatus(ev.message);
      else if (ev.type === "token") {
        asst.content += ev.content;
        if (!previous) appendToken(idx, ev.content);
      }
      else if (ev.type === "result") { asst.language = ev.language; asst.requested_language = ev.requested_language; asst.translated = ev.translated; asst.sources = ev.sources || []; asst.route = ev.route; asst.is_fallback = ev.is_fallback; asst.confidence = ev.confidence; asst.debug = ev.debug; }
      else if (ev.type === "error") asst.content = "⚠️ " + ev.message;
      else if (ev.type === "done") setStatus("");
    });
  } catch (err) {
    if (!myAbort || !myAbort.signal.aborted) asst.content = "⚠️ " + err.message;
  } finally {
    asst.pending = false; chat.updatedAt = Date.now();
    if (myAbort.signal.aborted) {
      if (previous) chat.messages[idx] = previous;
      else if (!asst.content) asst.content = "Answer interrupted. Regenerate to retry.";
    }
    if (currentAbort === myAbort) currentAbort = null;
    if (!currentAbort) setBusy(false);
    persist(); renderChats();
    if (chat.id === currentId) renderMessages();
    if (asst.debug && currentId === chat.id && !myAbort.signal.aborted) {
      if (inspectorPanel.classList.contains("open")) renderInspector();
      if (asst.language !== asst.requested_language) toast("Translation unavailable. Showing the source language.");
      if (readReply && playback.checked && !document.hidden) toggleSpeech(asst, messagesEl.children[idx]?.querySelector(".speak"));
    }
  }
}

async function sendMessage(text) {
  const chat = currentChat(); if (!chat || busy) return;
  if (chat.status === "indexing") { setStatus("Indexing documents, please wait..."); return; }
  if (!hasReadyDoc(chat)) { setStatus("Upload a document to start asking questions"); return; }
  stopSpeech(); abortStream();
  chat.messages.push({ id: uid(), role: "user", content: text });
  chat.updatedAt = Date.now();
  if (!chat.title || chat.title === "New chat") chat.title = text.slice(0, 40);
  persist(); renderChats();
  await runAssistant(chat, text);
}
async function regenerate(idx) {
  const chat = currentChat(); if (!chat || busy) return;
  let ui = -1; for (let i = idx - 1; i >= 0; i--) if (chat.messages[i].role === "user") { ui = i; break; }
  if (ui < 0) return;
  stopSpeech(); abortStream();
  const userText = chat.messages[ui].content;
  await runAssistant(chat, userText, idx);
}

/* ---------------- Inspector ---------------- */
let selectedAnswer = null;
const questionButtons = new WeakMap();
function reviewAnswer(answer) {
  if (selectedAnswer === answer) return;
  selectedAnswer = answer;
  for (const button of $("inspectQuestions").children) {
    button.setAttribute("aria-pressed", String(button === questionButtons.get(answer)));
  }
  const d = answer.debug || {};
  const text = $("inspectAnswer");
  setText(text, answer.content);
  text.scrollTop = 0;
  transitionText(text);
  const values = {
    traceRoute: d.route || answer.route || "Document search",
    traceGrade: d.crag_grade || "Not recorded",
    traceMethod: d.retrieval || "Document search",
    traceCount: d.chunks_in_index ?? "Unknown",
    traceTime: d.timings_ms?.total_ms == null ? "Not recorded" : d.timings_ms.total_ms + " ms",
  };
  for (const [id, value] of Object.entries(values)) {
    const cell = $(id);
    if (cell.textContent !== String(value)) {
      setText(cell, value);
      cell.scrollTop = 0;
      if (cell.scrollHeight > cell.clientHeight) cell.tabIndex = 0;
      else cell.removeAttribute("tabindex");
      transitionText(cell);
    }
  }
  const notes = [
    "Intent: " + (d.intent || "Not recorded"),
    "Verifier: " + (d.verifier_result || "Not recorded"),
    ...(d.fuzzy_matches?.length ? ["Fuzzy matches: " + d.fuzzy_matches.join(", ")] : []),
    ...(d.rewrites || []).map(q => "Rewrite: " + q)
  ];
  setText($("traceNotes"), notes.join("\n"));
  const chunks = d.chunks?.length ? d.chunks : (answer.sources || []);
  const sources = $("traceSources");
  const rows = chunks.map((c, i) => {
    const row = sources.children[i]?.classList.contains("chunk") ? sources.children[i] : node("div", "chunk");
    if (!row.children.length) row.append(node("div", "c-head"), node("div", "c-score"), node("div", "c-reason"), node("div", "c-body"));
    const label = c.grade?.label || c.grade || "Retrieved";
    const [rank, file, reason, body] = row.children;
    setText(rank, "Rank " + (i + 1) + " · " + (label === "Correct" ? "Retrieved" : label) + (c.page != null ? " · p." + c.page : ""));
    setText(file, c.file_name || c.source);
    setText(reason, c.grade?.explanation);
    setText(body, c.content);
    return row;
  });
  if (!rows.length) rows.push(node("p", "insp-empty", "No passages available."));
  syncRows(sources, rows);
  sources.scrollTop = 0;
  transitionText(sources);
}
function renderInspector() {
  const messages = currentChat()?.messages || [];
  const recent = [];
  for (let i = messages.length - 1; i > 0 && recent.length < 5; i--) {
    const answer = messages[i];
    if (answer.role !== "assistant" || answer.pending || messages[i-1].role !== "user") continue;
    const question = messages[i-1].content;
    let button = questionButtons.get(answer);
    if (!button) {
      button = node("button", "review-question", question);
      button.title = question;
      button.setAttribute("aria-controls", "inspectDetail");
      button.onclick = () => reviewAnswer(answer);
      questionButtons.set(answer, button);
    }
    recent.push({answer, button});
  }
  $("inspectorEmpty").hidden = !!recent.length;
  $("review").hidden = !recent.length;
  syncRows($("inspectQuestions"), recent.map(r => r.button));
  if (recent.length) {
    const keep = inspectorPanel.classList.contains("open") && recent.some(r => r.answer === selectedAnswer);
    if (!keep) reviewAnswer(recent[0].answer);
  } else selectedAnswer = null;
}
function openInspector() {
  renderInspector();
  inspectorPanel.classList.toggle("left", settings.sidebarSide === "right");
  inspectorPanel.inert = false;
  inspectorPanel.classList.add("open");
  inspectorPanel.setAttribute("aria-hidden", "false");
  overlay.classList.remove("hidden");
  overlay.classList.add("show");
  $("sidebar").inert = main.inert = true;
  $("inspectorClose").focus();
}
function closeInspector() {
  inspectorPanel.classList.remove("open");
  inspectorPanel.inert = true;
  inspectorPanel.setAttribute("aria-hidden", "true");
  overlay.classList.remove("show");
  overlay.classList.add("hidden");
  applyLayout();
  $("inspectorBtn").focus();
}
/* ---------------- Status / theme / layout ---------------- */
function refreshStatus() {
  const ready = chats.some(hasReadyDoc);
  kbChip.textContent = ready ? "Knowledge base: Ready" : "Knowledge base: Empty";
  kbChip.className = ready ? "kb-chip ready" : "kb-chip empty";
  modelChip.textContent = "PDF only";
}
function applyTheme(t) { document.documentElement.setAttribute("data-theme", t); theme = t; save(LS.theme, t); }
function applyLayout() {
  const collapsed = !!settings.collapsed;
  const width = clampW(settings.sidebarWidth || DEF_SB);
  app.classList.toggle("side-right", settings.sidebarSide === "right");
  app.classList.toggle("sb-collapsed", collapsed);
  app.style.setProperty("--sb-width", width + "px");
  $("sidebar").inert = collapsed;
  main.inert = mobile.matches && !collapsed;
  $("expandBtn").classList.toggle("hidden", !collapsed);
  $("expandBtn").setAttribute("aria-expanded", String(!collapsed));
  sbResizer.setAttribute("aria-valuenow", width);
}
mobile.addEventListener("change", () => { settings.collapsed = mobile.matches; applyLayout(); });
sbResizer.addEventListener("keydown", e => {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
  e.preventDefault();
  const step = (settings.sidebarSide === "right" ? -1 : 1) * (e.key === "ArrowRight" ? 12 : -12);
  settings.sidebarWidth = e.key === "Home" ? MIN_SB : e.key === "End" ? MAX_SB : clampW(settings.sidebarWidth + step);
  applyLayout(); persist();
});
$("drawerBackdrop").onclick = hideMobileSidebar;
$("openPrivacy").onclick = () => $("privacyDialog").showModal();
$("closePrivacy").onclick = () => $("privacyDialog").close();
window.addEventListener("storagechoice", () => { persist(); save(LS.theme, theme); });

/* ---------------- Events ---------------- */
$("newChatBtn").addEventListener("click", newChat);
$("collapseBtn").addEventListener("click", () => { settings.collapsed = true; applyLayout(); persist(); $("expandBtn").focus(); });
$("expandBtn").addEventListener("click", () => { settings.collapsed = false; applyLayout(); persist(); $("collapseBtn").focus(); });
$("sideToggle").addEventListener("click", () => { settings.sidebarSide = settings.sidebarSide === "right" ? "left" : "right"; applyLayout(); persist(); if (inspectorPanel.classList.contains("open")) inspectorPanel.classList.toggle("left", settings.sidebarSide === "right"); });
$("attachBtn").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", (e) => { uploadFiles(e.target.files); fileInput.value = ""; });
docChip.addEventListener("click", (e) => { e.stopPropagation(); docPopover.classList.contains("hidden") ? openPopover() : closePopover(); });
$("inspectorBtn").addEventListener("click", () => inspectorPanel.classList.contains("open") ? closeInspector() : openInspector());
$("inspectorClose").addEventListener("click", closeInspector);
overlay.addEventListener("click", closeInspector);
$("themeBtn").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
$("modalCancel").addEventListener("click", closeModal);
$("modalConfirm").addEventListener("click", () => { const fn = pendingConfirm; closeModal(); if (fn) fn(); });
modal.addEventListener("cancel", () => { pendingConfirm = null; });
modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
chatForm.addEventListener("submit", (e) => { e.preventDefault(); const t = chatInput.value.trim(); if (!t || busy || recording) return; chatInput.value = ""; chatInput.style.height = "auto"; sendMessage(t); });
chatInput.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !chatInput.disabled) { e.preventDefault(); chatForm.requestSubmit(); } });
chatInput.addEventListener("input", () => { chatInput.style.height = "auto"; chatInput.style.height = Math.min(chatInput.scrollHeight, 220) + "px"; });
document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;
  const panel = inspectorPanel.classList.contains("open");
  if (e.key === "Escape") {
    if (panel) return closeInspector();
    if (!ctxMenu.classList.contains("hidden")) return closeChatMenu();
    if (!docPopover.classList.contains("hidden")) { closePopover(); docChip.focus(); return; }
    if (mobile.matches && !settings.collapsed) { hideMobileSidebar(); $("expandBtn").focus(); }
    return;
  }
  if (e.key === "Tab") {
    const scope = panel ? inspectorPanel : !ctxMenu.classList.contains("hidden") ? ctxMenu :
        !docPopover.classList.contains("hidden") ? docPopover : mobile.matches && !settings.collapsed ? $("sidebar") : null;
    if (scope) {
      const controls = [...scope.querySelectorAll("button, input, summary, [tabindex='0']")].filter(el => el.offsetWidth && !el.disabled);
      const first = controls[0], last = controls.at(-1);
      if (e.shiftKey && first === document.activeElement) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && last === document.activeElement) { e.preventDefault(); first.focus(); }
    }
    return;
  }
  if (panel) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault(); settings.collapsed = false; applyLayout(); activateSearch(); return;
  }
  if (ctxMenu.classList.contains("hidden") || menuChatId == null) return;
  const k = e.key.toLowerCase(); if (k === "p") { e.preventDefault(); const id = menuChatId; closeChatMenu(); pinChat(id); } else if (k === "r") { e.preventDefault(); const id = menuChatId; closeChatMenu(); editingId = id; renderChats(); } else if (k === "d") { e.preventDefault(); const id = menuChatId; closeChatMenu(); askDeleteChat(id); }
});


/* ---------------- Account ---------------- */
const channel = "BroadcastChannel" in window ? new BroadcastChannel("rf-session") : null;
function leaveWorkspace() {
  cancelVoice();
  stopSpeech();
  abortStream();
  document.body.replaceChildren();
  location.replace(location.pathname);
}
if (channel) channel.onmessage = leaveWorkspace;
$("logout").addEventListener("click", async () => {
  try {
    if (!(await api("/auth/logout", { method: "POST" })).ok) throw new Error();
    channel?.postMessage("logout");
    leaveWorkspace();
  } catch { toast("Sign out failed. Check your connection and try again."); }
});
async function checkSession() {
  if (!csrf || document.hidden) return;
  try {
    const me = await api("/api/me");
    if (!me.ok || (await me.json()).csrf !== csrf) leaveWorkspace();
  } catch { app.classList.add("hidden"); $("startup").classList.remove("hidden"); return; }
  app.classList.remove("hidden");
  $("startup").classList.add("hidden");
}
window.addEventListener("pageshow", (e) => { if (e.persisted) leaveWorkspace(); });
window.addEventListener("pagehide", () => { stopSpeech(); app.classList.add("hidden"); });
async function init() {
  const response = await api("/api/history");
  if (!response.ok) throw new Error();
  const me = await response.json();
  modelName.textContent = me.model;
  csrf = me.csrf;
  $("accountEmail").textContent = $("accountEmail").title = me.email;
  $("avatar").textContent = me.email[0].toUpperCase();
  chats = me.chats;
  if (!chats.length) chats.push(newChatObj());
  currentId = chats[0].id;
  applyTheme(theme); applyLayout(); initResizer();
  if (settings.collapsed) $("expandBtn").classList.remove("hidden");
  $("startup").classList.add("hidden");
  app.classList.remove("hidden");
  renderChats(); renderMessages(); refreshStatus(); updateComposer();
  document.addEventListener("visibilitychange", checkSession);
  setInterval(checkSession, 60000);
}
document.addEventListener("DOMContentLoaded", () => init().catch(() => { $("startup").textContent = "Could not load your history. Refresh the page to retry."; }));
