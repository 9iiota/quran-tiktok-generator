"use strict";

/* ------------------------------------------------------------------ helpers */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const enc = encodeURIComponent;

async function api(path, options = {}) {
  const init = { method: options.method || (options.body ? "POST" : "GET"), headers: {} };
  if (options.body instanceof FormData) init.body = options.body;
  else if (options.body) { init.body = JSON.stringify(options.body); init.headers["Content-Type"] = "application/json"; }
  const response = await fetch(path, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function toast(message, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("#toasts").append(el);
  setTimeout(() => { el.style.transition = "opacity .4s"; el.style.opacity = "0"; }, kind === "bad" ? 7000 : 3800);
  setTimeout(() => el.remove(), kind === "bad" ? 7500 : 4300);
}

async function attempt(fn, button) {
  if (button) button.disabled = true;
  try { return await fn(); }
  catch (error) { toast(error.message, "bad"); }
  finally { if (button) button.disabled = false; }
}

function ago(seconds) {
  const s = Date.now() / 1000 - seconds;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(seconds * 1000).toLocaleDateString();
}

/* Preferences live in gui_prefs.json on the server (loaded by /prefs.js before
   this script), so they survive restarts of the app window. */
const PREFS = window.QTG_PREFS || {};
const pending = {};
let saveTimer = null;
const store = {
  get(key, fallback) { return PREFS[key] ?? fallback; },
  set(key, value) {
    PREFS[key] = value; pending[key] = value;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      const body = { ...pending };
      for (const k of Object.keys(pending)) delete pending[k];
      api("/api/prefs", { body }).catch(() => Object.assign(pending, body));
    }, 300);
  },
};

const ICON = {
  play: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 4.5v15l12-7.5z"/></svg>',
  split: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 12h14M12 5v4M12 15v4"/></svg>',
  up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M6 14l6-6 6 6"/></svg>',
  down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M6 10l6 6 6-6"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12"/></svg>',
  plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 5v14M5 12h14"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4"/></svg>',
  close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  dice: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="4" y="4" width="16" height="16" rx="3.5"/><circle cx="9" cy="9" r="1.2" fill="currentColor"/><circle cx="15" cy="15" r="1.2" fill="currentColor"/><circle cx="15" cy="9" r="1.2" fill="currentColor"/><circle cx="9" cy="15" r="1.2" fill="currentColor"/></svg>',
  upload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 16V4M7 9l5-5 5 5M5 20h14"/></svg>',
  again: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5"/></svg>',
  folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 7.5A1.5 1.5 0 0 1 4.5 6H10l2 2h7.5A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/></svg>',
  video: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>',
  expand: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/></svg>',
};

/* ------------------------------------------------------------------ themes */

// The colours of each style are in style.css.
const STYLES = [
  { id: "dark", name: "Dark", mode: "dark" },
  { id: "black", name: "Black", mode: "dark" },
  { id: "midnight", name: "Midnight", mode: "dark" },
  { id: "pine", name: "Pine", mode: "dark" },
  { id: "plum", name: "Plum", mode: "dark" },
  { id: "light", name: "Light", mode: "light" },
  { id: "mist", name: "Mist", mode: "light" },
  { id: "sage", name: "Sage", mode: "light" },
  { id: "blush", name: "Blush", mode: "light" },
];
// A theme of an older version that no longer exists: Parchment was the light one.
const currentStyle = () => {
  const id = store.get("theme", "dark");
  return STYLES.find((t) => t.id === (id === "parchment" ? "light" : id)) || STYLES[0];
};
const swatch = (t) => `<span class="swatch" data-theme="${t.id}" data-mode="${t.mode}"></span>`;

function applyStyle() {
  const style = currentStyle(), button = document.getElementById("style");
  Object.assign(document.documentElement.dataset, { theme: style.id, mode: style.mode });
  if (button) button.innerHTML = `${swatch(style)} ${style.name}`;
}
applyStyle();  // before the first paint: no flash

/* Fullscreen video: in the app window, make the window itself go fullscreen too
   (in a browser this happens by itself). */
document.addEventListener("fullscreenchange", () => {
  const api = window.pywebview && window.pywebview.api;
  if (api && api.set_fullscreen) api.set_fullscreen(!!document.fullscreenElement);
});

function wireStyles() {
  const button = $("#style"), list = $("#style-list");
  const show = (open) => {
    list.classList.toggle("hidden", !open);
    button.setAttribute("aria-expanded", open);
    if (open) $('[aria-checked="true"]', list).focus();
  };
  const draw = () => {
    list.innerHTML = ["dark", "light"].map((mode) => `<div class="group">${mode === "dark" ? "Dark" : "Light"} styles</div>` +
      STYLES.filter((t) => t.mode === mode).map((t) => `<button role="menuitemradio" aria-checked="${t === currentStyle()}" data-style="${t.id}">${swatch(t)} ${t.name}</button>`).join("")).join("");
  };
  button.addEventListener("click", () => { draw(); show(list.classList.contains("hidden")); });
  // The menu stays open, so you can try a few.
  list.addEventListener("click", (e) => {
    const choice = e.target.closest("[data-style]");
    if (!choice) return;
    store.set("theme", choice.dataset.style);
    applyStyle(); draw();
    $('[aria-checked="true"]', list).focus();
  });
  list.addEventListener("keydown", (e) => {
    const items = $$("button", list), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { e.preventDefault(); items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus(); }
    if (e.key === "Escape") { show(false); button.focus(); }
  });
  document.addEventListener("pointerdown", (e) => { if (!e.target.closest(".style-menu")) show(false); });
  applyStyle();
}

/* ------------------------------------------------------------------ state */

const S = {
  state: null,
  account: null,
  library: [],
  view: store.get("view", "make"),
  make: { reciter: null, rid: null, video: null, verses: "",
          continuous: false, preview: false, keepDuration: false, ...store.get("make", {}) },
  random: { words: "", noTrack: false },
  lib: { rid: null, tab: "lines", filter: "", detail: null, rows: null, languages: [], videos: null, dirty: false, checks: null },
  stats: { filter: "" },
  jobs: [],
  dismissed: new Set(store.get("dismissed", [])),
};

/* ------------------------------------------------------------------ boot */

async function boot() {
  S.state = await api("/api/state");
  const accounts = S.state.accounts.map((a) => a.name);
  S.account = accounts.includes(store.get("account")) ? store.get("account") : S.state.default_account;
  const select = $("#account");
  select.innerHTML = S.state.accounts.map((a) => `<option value="${esc(a.name)}">${esc(a.name)} (${esc(a.language)})</option>`).join("");
  select.value = S.account;
  select.addEventListener("change", async () => {
    S.account = select.value; store.set("account", S.account);
    await loadLibrary(); render();
  });
  $$(".nav button").forEach((b) => b.addEventListener("click", () => go(b.dataset.view)));
  wireStyles();
  await loadLibrary();
  go(S.view);
  pollJobs();
}

async function loadLibrary() {
  S.library = await api(`/api/library?account=${enc(S.account)}`);
}

function go(view) {
  if (view !== "library" && S.lib.dirty && !confirm("You have unsaved changes in the line editor. Leave without saving?")) return;
  if (view !== "settings" && S.settingsDraft && Object.keys(S.settingsDraft).length &&
      !confirm("You have unsaved settings. Leave without saving?")) return;
  if (view !== "settings") S.settingsDraft = {};
  if (view !== "library") S.lib.dirty = false;
  S.view = view; store.set("view", view);
  $$(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  render();
}

function render() {
  const view = $("#view");
  view.scrollTop = 0;
  view.classList.toggle("fixed", S.view === "make");
  ({ make: renderMake, library: renderLibrary, stats: renderStats, videos: renderVideos, clips: renderClips,
     folders: renderFolders, settings: renderSettings })[S.view](view);
}

/* ------------------------------------------------------------------ make */

function reciters() {
  const map = new Map();
  for (const r of S.library) {
    const entry = map.get(r.reciter) || { name: r.reciter, total: 0, ready: 0 };
    entry.total++; if (r.ready) entry.ready++;
    map.set(r.reciter, entry);
  }
  return [...map.values()].sort((a, b) => a.name.localeCompare(b.name));
}

function renderMake(view) {
  const m = S.make;
  store.set("make", { reciter: m.reciter, rid: m.rid, video: m.video, continuous: m.continuous,
                      preview: m.preview, keepDuration: m.keepDuration });
  const recitation = S.library.find((r) => r.id === m.rid);
  const video = recitation && m.video != null ? recitation.videos[m.video] : null;

  view.innerHTML = `
    <div class="make-grid">
      <div class="columns">
        <div class="panel">
          <div class="panel-head"><h3>Reciter</h3><span class="count" id="c-rec"></span></div>
          <div class="col-search"><div class="search">${ICON.search}<input class="input" id="f-rec" placeholder="Search reciters"></div></div>
          <div class="list" id="l-rec"></div>
        </div>
        <div class="panel">
          <div class="panel-head"><h3>Recitation</h3><span class="count" id="c-rcn"></span></div>
          <div class="list" id="l-rcn"></div>
        </div>
        <div class="panel">
          <div class="panel-head"><h3>Video</h3><span class="count" id="c-vid"></span></div>
          <div class="list" id="l-vid"></div>
        </div>
      </div>
      <aside class="side">
        <div id="summary"></div>
        <div class="random-card">
          <h2>Random video</h2>
          <p>Picks a finished video, favouring the ones made least often for ${esc(S.account)}.</p>
          <div class="search">${ICON.search}<input class="input" id="r-words" placeholder="Only from… (e.g. luhaidan)" value="${esc(S.random.words)}"></div>
          <label class="toggle" style="margin-top:8px"><input type="checkbox" id="r-notrack" ${S.random.noTrack ? "checked" : ""}><span class="track"></span>
            <span class="label">Don't track<small>Equal chances for every video, nothing counted</small></span></label>
          ${recitation ? "" : bgRowMarkup(m.bg ? "(only videos short enough)" : "")}
          <button class="btn big" id="b-random" style="width:100%;margin-top:10px">${ICON.dice} Make a random video</button>
        </div>
      </aside>
    </div>`;

  const recFilter = $("#f-rec");
  const drawReciters = () => {
    const q = recFilter.value.trim().toLowerCase();
    const list = reciters().filter((r) => !q || r.name.toLowerCase().includes(q));
    $("#c-rec").textContent = `${list.length}`;
    $("#l-rec").innerHTML = list.map((r) => `
      <button class="item ${r.name === m.reciter ? "active" : ""}" data-name="${esc(r.name)}">
        <span class="main-text"><span class="title">${esc(r.name)}</span>
        <span class="meta">${r.total} recitation${r.total === 1 ? "" : "s"}${r.ready < r.total ? ` · ${r.total - r.ready} unfinished` : ""}</span></span>
      </button>`).join("") || `<div class="empty">No reciters match.</div>`;
    $$("#l-rec .item").forEach((b) => b.addEventListener("click", () => {
      m.reciter = b.dataset.name; m.rid = null; m.video = null; m.verses = "";
      const own = S.library.filter((r) => r.reciter === m.reciter);
      if (own.length === 1) { m.rid = own[0].id; if (own[0].videos.length === 1) m.video = 0; }
      render();
    }));
  };
  recFilter.addEventListener("input", drawReciters);
  drawReciters();
  const active = $("#l-rec .item.active");
  if (active) active.scrollIntoView({ block: "nearest" });

  const own = S.library.filter((r) => r.reciter === m.reciter);
  $("#c-rcn").textContent = m.reciter ? `${own.length}` : "";
  $("#l-rcn").innerHTML = !m.reciter ? `<div class="empty">Pick a reciter first</div>` :
    own.map((r) => {
      const state = r.problem ? "problem" : r.ready ? "ready" : r.has_lines ? "markers" : "";
      const note = r.problem ? "needs attention" : r.ready ? `${r.videos.length} video${r.videos.length === 1 ? "" : "s"}` : r.has_lines ? "no markers yet" : "new: text not fetched yet";
      return `<button class="item ${r.id === m.rid ? "active" : ""}" data-id="${esc(r.id)}">
        <span class="dot ${state}"></span>
        <span class="main-text"><span class="title">${esc(r.folder)}</span><span class="meta">${note}</span></span>
        <span class="ar-name">${esc(r.arabic_name)}</span></button>`;
    }).join("");
  $$("#l-rcn .item").forEach((b) => b.addEventListener("click", () => {
    m.rid = b.dataset.id; m.verses = "";
    const r = S.library.find((x) => x.id === m.rid);
    m.video = r && r.videos.length === 1 ? 0 : null;
    render();
  }));

  $("#c-vid").textContent = recitation ? `${recitation.videos.length}` : "";
  $("#l-vid").innerHTML = !recitation ? `<div class="empty">Then a recitation</div>` :
    recitation.problem ? `<div class="empty">${esc(recitation.problem)}</div>` :
    recitation.videos.map((v) => `
      <button class="item ${v.index === m.video ? "active" : ""}" data-index="${v.index}">
        <span class="num">${esc(v.label)}</span>
        <span class="main-text"><span class="title">${esc(v.name || "")}</span>
        <span class="meta">${[v.never ? "never picked at random" : v.count ? `made ${v.count}×` : "never made", v.continuous ? "continuous" : "", v.background ? "own background" : ""].filter(Boolean).join(" · ")}</span></span>
      </button>`).join("");
  $$("#l-vid .item").forEach((b) => b.addEventListener("click", () => { m.video = +b.dataset.index; m.verses = ""; render(); }));

  renderSummary(recitation, video);

  wireBgRow($(".random-card", view));
  $("#r-words").addEventListener("input", (e) => { S.random.words = e.target.value; });
  $("#r-notrack").addEventListener("change", (e) => { S.random.noTrack = e.target.checked; });
  $("#b-random").addEventListener("click", (e) => attempt(async () => {
    const job = await api("/api/make", { body: { random: true, words: S.random.words, no_track: S.random.noTrack,
      account: S.account, continuous: m.continuous, preview: m.preview, keep_duration: m.keepDuration, ...bgParams() } });
    toast(`Random pick: ${job.title}`, "good");
    pollJobs();
  }, e.currentTarget));
}

/* "Background video, this time only": one file as the whole background of the
   next video(s) made here, chosen or random. Not saved in videos.yaml. Shown in
   the summary, or under "Random video" while nothing is chosen. */
function bgRowMarkup(note = "") {
  const m = S.make;
  return `<div class="field-label" style="margin-top:12px">Background video, this time only${note ? ` <span>${note}</span>` : ""}</div>
    <div class="row bg-row">
      <input class="input" data-bg placeholder="Random clips" value="${esc(m.bg || "")}" title="One video as the whole background, played from the start second. Not saved in videos.yaml.">
      <button class="btn small" data-bg-pick>Browse</button>
      ${m.bg ? `<input class="input bg-start" data-bg-start type="number" min="0" step="0.1" value="${esc(m.bgStart ?? 0)}" title="Seconds into the background video to start">
      <button class="icon-btn" data-bg-clear title="Back to random clips">×</button>` : ""}
    </div>`;
}

function wireBgRow(root) {
  const m = S.make, input = $("[data-bg]", root);
  if (!input) return;
  input.addEventListener("change", (e) => { m.bg = e.target.value.trim().replace(/^"|"$/g, ""); render(); });
  $("[data-bg-pick]", root).addEventListener("click", (e) => attempt(async () => {
    const res = await api("/api/make/pick-background", { body: {} });
    if (res.path) { m.bg = res.path; render(); }
  }, e.currentTarget));
  const start = $("[data-bg-start]", root);
  if (start) start.addEventListener("change", (e) => { m.bgStart = e.target.value; render(); });
  const clear = $("[data-bg-clear]", root);
  if (clear) clear.addEventListener("click", () => { m.bg = ""; m.bgStart = 0; render(); });
}

function bgParams() {
  const m = S.make;
  return m.bg ? { background: m.bg, background_start: +m.bgStart || 0 } : {};
}

/* Open a recitation's folder in Explorer, or one of its files in its own app
   (chapter.csv in Excel, Markers.csv, the audio in Audition...). */
function openRecitation(rid, what = "folder", button) {
  return attempt(async () => {
    const res = await api("/api/recitation/open", { body: { r: rid, what } });
    toast(`Opened ${res.path.split(/[\\/]/).pop()}`, "good");
  }, button);
}

/* A still from one of the account's clips, behind the frame on the Make page.
   Only decoration: without clips the frame just stays dark. */
const stills = {};
async function showStill() {
  const account = S.account;
  stills[account] = stills[account] || (async () => {
    const folder = (await api("/api/clip-folders")).find((f) => f.accounts.includes(account) && f.total > f.disabled);
    if (!folder) return null;
    const data = await api(`/api/clip-folder?f=${enc(folder.id)}`);
    const clips = data.clips.filter((c) => !c.disabled);
    return clipUrl(data, clips[Math.floor(Math.random() * clips.length)], true);
  })().catch(() => null);
  const url = await stills[account];
  const img = $("#f-still");
  if (!img || !url || account !== S.account) return;
  img.onload = () => { img.hidden = false; };
  img.src = url;
}

/* The footage of a made video only fits that same recitation and cut. */
function reuseApplies(m) {
  return !!(m.reuse && m.reuse.rid === m.rid &&
            (m.verses ? m.verses === m.reuse.verses : !m.reuse.verses && m.video === m.reuse.video));
}

function renderSummary(recitation, video) {
  const m = S.make;
  const box = $("#summary");
  const toggles = `
    <div class="options">
      <label class="toggle"><input type="checkbox" id="o-cont" ${m.continuous ? "checked" : ""}><span class="track"></span>
        <span class="label">Continuous footage<small>Clips carry over between lines and verses</small></span></label>
      <label class="toggle"><input type="checkbox" id="o-prev" ${m.preview ? "checked" : ""}><span class="track"></span>
        <span class="label">Quick preview<small>Fast, lower quality encode</small></span></label>
      <label class="toggle"><input type="checkbox" id="o-keep" ${m.keepDuration ? "checked" : ""}><span class="track"></span>
        <span class="label">Keep real duration<small>Skip the 59s header trick for long videos</small></span></label>
    </div>`;

  const verses = recitation ? m.verses || (video ? video.label : "") : "";
  const label = verses ? `${recitation.chapter}:${verses}` : "";
  const name = video && video.name && !m.verses ? ` (${video.name})` : "";
  box.innerHTML = `
    <div class="next">
      <div class="frame"><img id="f-still" alt="" hidden>
        ${recitation ? `<div class="f-text"><span class="f-ar">${esc(recitation.arabic_name)}</span><span class="f-verses">${esc(label)}</span></div>` : ""}</div>
      <div class="next-info">
        ${recitation ? `
          <div class="surah">${esc(recitation.surah)}</div>
          <div class="verses">${label ? esc(label + name) : "Choose a video"}</div>
          <div class="reciter">${esc(recitation.reciter)}</div>
          <button class="link-btn" id="o-folder" title="Open this recitation's folder in Explorer">${ICON.folder} Open folder</button>`
        : `<p class="prompt">Choose a reciter, a recitation and a video.</p>`}
        ${!recitation || recitation.ready
          ? `<button class="btn primary big" id="b-make" ${verses ? "" : "disabled"}>Make video</button>`
          : `<button class="btn primary big" id="b-setup">Set up in library</button>`}
      </div>
    </div>
    ${!recitation || recitation.ready ? "" : `<div class="callout" style="margin:14px 0 0">${recitation.has_lines ? "This recitation has no markers yet." : "This is a new folder: its text hasn't been fetched yet."}</div>`}
    ${toggles}
    ${recitation ? `
      <div class="row"><input class="input" id="o-verses" placeholder="Other verses, e.g. 5-9" value="${esc(m.verses)}"></div>
      ${bgRowMarkup()}
      ${reuseApplies(m) ? `<label class="toggle reuse"><input type="checkbox" id="o-reuse" ${m.reuse.on ? "checked" : ""}><span class="track"></span>
        <span class="label">Reuse that video's footage<small>Same clips at the same moments; off = new random footage</small></span></label>` : ""}` : ""}`;
  showStill();

  const remember = () => store.set("make", { reciter: m.reciter, rid: m.rid, video: m.video, continuous: m.continuous,
                                             preview: m.preview, keepDuration: m.keepDuration });
  $("#o-cont").addEventListener("change", (e) => { m.continuous = e.target.checked; remember(); });
  $("#o-prev").addEventListener("change", (e) => { m.preview = e.target.checked; remember(); });
  $("#o-keep").addEventListener("change", (e) => { m.keepDuration = e.target.checked; remember(); });
  const reuseBox = $("#o-reuse");
  if (reuseBox) reuseBox.addEventListener("change", (e) => { m.reuse.on = e.target.checked; });
  const versesInput = $("#o-verses");
  if (versesInput) versesInput.addEventListener("change", (e) => { m.verses = e.target.value.trim(); render(); });
  wireBgRow(box);
  const folder = $("#o-folder");
  if (folder) folder.addEventListener("click", (e) => openRecitation(recitation.id, "folder", e.currentTarget));
  const setup = $("#b-setup");
  if (setup) setup.addEventListener("click", () => { S.lib.rid = m.rid; S.lib.detail = null; go("library"); });
  const make = $("#b-make");
  if (make) make.addEventListener("click", (e) => attempt(async () => {
    const body = { rid: m.rid, account: S.account, continuous: m.continuous, preview: m.preview, keep_duration: m.keepDuration };
    if (m.verses) body.verses = m.verses; else body.video = m.video;
    if (reuseApplies(m) && m.reuse.on) body.plan = m.reuse.path;
    else Object.assign(body, bgParams());
    const job = await api("/api/make", { body });
    toast(`Making ${job.title}`, "good");
    pollJobs();
  }, e.currentTarget));
}

/* ------------------------------------------------------------------ jobs dock */

let pollTimer = null;
async function pollJobs() {
  clearTimeout(pollTimer);
  try { S.jobs = await api("/api/jobs"); } catch { /* server busy */ }
  drawDock();
  const busy = S.jobs.some((j) => j.status === "queued" || j.status === "running");
  pollTimer = setTimeout(pollJobs, busy ? 700 : 4000);
}

let doneSeen = new Set();
function drawDock() {
  const visible = S.jobs.filter((j) => !S.dismissed.has(j.id)).slice(0, 4);
  for (const job of visible) {
    if (job.status === "done" && !doneSeen.has(job.id)) {
      doneSeen.add(job.id);
      if (doneSeen.size > 0 && job.finished > Date.now() / 1000 - 10) {
        toast(`Ready: ${job.title}`, "good");
        if (S.view === "videos") render();
      }
    }
  }
  $("#dock").innerHTML = visible.map((j) => `
    <div class="job ${j.status}" data-id="${j.id}">
      <div class="top">
        ${j.status === "running" || j.status === "queued" ? '<span class="spin"></span>' : `<span class="dot ${j.status === "done" ? "ready" : j.status === "failed" ? "problem" : "markers"}"></span>`}
        <span class="name">${esc(j.title)}</span>
        ${j.status === "running" || j.status === "queued"
          ? (j.cancel_requested ? "" : `<button class="btn small ghost" data-act="cancel" title="Stop making this video">Cancel</button>`)
          : `<button class="icon-btn" data-act="dismiss" title="Dismiss">${ICON.close}</button>`}
      </div>
      ${j.status === "running" || j.status === "queued" ? `
        <div class="bar"><i style="width:${Math.round(j.progress * 100)}%"></i></div>
        <div class="job-stage"><span>${esc(j.status === "queued" ? "Waiting in line" : j.stage)}</span><span>${Math.round(j.progress * 100)}%</span></div>` : ""}
      ${j.status === "done" ? `<div class="actions"><button class="btn primary small" data-act="review">${ICON.play} Review</button>
        <button class="btn small" data-act="upload">${ICON.upload} Upload</button></div>` : ""}
      ${j.status === "stopped" ? `<div class="error" style="color:var(--amber)">${esc(j.error || (j.log || []).slice(-1)[0] || "Stopped")}</div>
        <div class="actions"><button class="btn small" data-act="setup">Open in library</button>
          <button class="btn small" data-act="folder">${ICON.folder} Folder</button></div>` : ""}
      ${j.status === "failed" ? `<div class="error">${esc(j.error)}</div>
        ${j.params && j.params.rid ? `<div class="actions"><button class="btn small" data-act="setup">Open in library</button>
          <button class="btn small" data-act="folder">${ICON.folder} Folder</button></div>` : ""}` : ""}
      ${j.status === "cancelled" ? `<div class="job-stage"><span>Cancelled · nothing was saved</span></div>` : ""}
    </div>`).join("");
  $$("#dock .job").forEach((card) => {
    const job = S.jobs.find((j) => j.id === card.dataset.id);
    $$("[data-act]", card).forEach((b) => b.addEventListener("click", (e) => {
      const act = b.dataset.act;
      if (act === "dismiss") { S.dismissed.add(job.id); store.set("dismissed", [...S.dismissed].slice(-200)); drawDock(); }
      if (act === "review") openReview({ path: job.video, caption: job.caption, title: job.title, job });
      if (act === "upload") uploadVideo(job.video, e.currentTarget, job);
      if (act === "setup") { S.lib.rid = job.params.rid; S.lib.detail = null; go("library"); }
      if (act === "folder") openRecitation(job.params.rid, "folder", b);
      if (act === "cancel") attempt(async () => { await api(`/api/jobs/${job.id}/cancel`, { body: {} }); pollJobs(); }, b);
    }));
  });
}

/* ------------------------------------------------------------------ review */

const counted = new Set();

async function applyCount(job, checked) {
  if (!job || !job.count_key || !checked || counted.has(job.id)) return;
  counted.add(job.id);
  const res = await api("/api/count", { body: { account: job.params.account || S.account, key: job.count_key, delta: 1 } });
  toast(`Counted in the random history: made ${res.count}×`, "good");
  loadLibrary();
}

async function uploadVideo(path, button, job, countBox) {
  return attempt(async () => {
    const res = await api("/api/videos/upload", { body: { path, account: job?.params?.account } });
    toast(res.caption ? `Brave opened (${res.profile}). Caption copied: ${res.caption}` : `Brave opened (${res.profile})`, "good");
    if (job) await applyCount(job, countBox ? countBox.checked : !!job.random_key);
  }, button);
}

function openReview({ path, caption, title, job }) {
  const modal = $("#modal");
  const canCount = job && job.count_key && !counted.has(job.id);
  modal.innerHTML = `
    <div class="overlay">
      <div class="review">
        <div class="stage"><video src="/media/video?path=${enc(path)}" controls preload="metadata" playsinline></video></div>
        <div class="review-side">
          
          <h2>${esc(title || caption)}</h2>
          <div class="caption-box"><small>TikTok caption</small>${esc(caption || "")}</div>
          ${canCount ? `<label class="toggle" style="margin-bottom:14px"><input type="checkbox" id="rv-count" ${job.random_key ? "checked" : ""}><span class="track"></span>
            <span class="label">Count in random history<small>${job.random_key ? "Random pick: counted when you keep it" : "Random picks will treat it as made once more"}</small></span></label>` : ""}
          <div id="rv-never"></div>
          <div class="buttons">
            <button class="btn primary big wide" id="rv-upload">${ICON.upload} Upload to TikTok</button>
            ${job ? `<button class="btn" id="rv-again">${ICON.again} Again</button>` : ""}
            <button class="btn ${job ? "" : "wide"}" id="rv-folder">${ICON.folder} Show file</button>
            <button class="btn danger" id="rv-delete">${ICON.trash} Delete</button>
            <button class="btn" id="rv-done">Done</button>
          </div>
          <div class="note">Upload opens TikTok in the account's Brave profile and selects the file in Explorer; the caption is on your clipboard. Nothing is posted for you.</div>
          <div class="remake" id="rv-remake"><div class="remake-title">This video</div><div class="note"><span class="spin" style="display:inline-block;vertical-align:middle"></span></div></div>
        </div>
      </div>
    </div>`;
  // Every video starts at the volume you last used (40% the very first time).
  const player = $("video", modal);
  player.volume = Math.min(Math.max(store.get("volume", 0.4), 0), 1);
  player.muted = !!store.get("muted", false);
  player.addEventListener("volumechange", () => { store.set("volume", player.volume); store.set("muted", player.muted); });
  const close = () => { const v = $("video", modal); if (v) v.pause(); modal.innerHTML = ""; };
  const countBox = $("#rv-count");
  $(".overlay", modal).addEventListener("click", (e) => { if (e.target.classList.contains("overlay")) close(); });
  $("#rv-upload").addEventListener("click", (e) => uploadVideo(path, e.currentTarget, job, countBox));
  $("#rv-folder").addEventListener("click", (e) => attempt(() => api("/api/videos/show", { body: { path } }), e.currentTarget));
  $("#rv-done").addEventListener("click", (e) => attempt(async () => { await applyCount(job, countBox && countBox.checked); close(); }, e.currentTarget));
  $("#rv-delete").addEventListener("click", (e) => attempt(async () => {
    if (!confirm("Delete this video? This can't be undone.")) return;
    $("video", modal).removeAttribute("src"); $("video", modal).load();
    await api("/api/videos/delete", { body: { path } });
    if (job) { S.dismissed.add(job.id); store.set("dismissed", [...S.dismissed]); drawDock(); }
    toast("Deleted");
    close();
    if (S.view === "videos") render();
  }, e.currentTarget));
  const again = $("#rv-again");
  if (again) again.addEventListener("click", (e) => attempt(async () => {
    const next = await api("/api/make", { body: { ...job.params, plan: undefined } });
    toast(`Making it again with new footage: ${next.title}`, "good");
    close(); pollJobs();
  }, e.currentTarget));
  let fullscreenAt = 0;
  document.addEventListener("fullscreenchange", () => { fullscreenAt = Date.now(); });
  document.addEventListener("keydown", function onKey(e) {
    // Esc that leaves fullscreen should only leave fullscreen, not close the review.
    if (e.key !== "Escape" || document.fullscreenElement || Date.now() - fullscreenAt < 500) return;
    close(); document.removeEventListener("keydown", onKey);
  });
  drawRemake(path, close);
}

/* "Never pick at random" for the video being reviewed: applied right away, for
   every account, and undone the same way (also on the Random history page). */
function drawNeverPick(info) {
  const box = $("#rv-never");
  if (!box || !info.random_key) return;
  box.innerHTML = `<label class="toggle" style="margin-bottom:14px"><input type="checkbox" id="rv-never-box" ${info.never ? "checked" : ""}><span class="track"></span>
    <span class="label">Never pick at random<small>Random videos skip it, for every account. You can still make it yourself.</small></span></label>`;
  const input = $("#rv-never-box");
  input.addEventListener("change", () => attempt(async () => {
    try {
      await api("/api/never", { body: { key: info.random_key, never: input.checked } });
    } catch (error) { input.checked = !input.checked; throw error; }
    toast(input.checked ? "Random videos will skip this one" : "This video can be picked at random again", "good");
    loadLibrary();  // the Make page shows "never picked at random" next to it
  }));
}

async function drawRemake(path, close) {
  const box = $("#rv-remake");
  let info;
  try { info = await api(`/api/videos/info?path=${enc(path)}`); }
  catch (error) { if (box) box.innerHTML = `<div class="remake-title">This video</div><div class="note">${esc(error.message)}</div>`; return; }
  if (!box || !box.isConnected) return;
  if (info.problem) {
    box.innerHTML = `<div class="remake-title">This video</div><div class="note">${esc(info.problem)}</div>`;
    return;
  }
  drawNeverPick(info);
  const made = info.made;
  const options = [made.account, made.continuous ? "continuous" : "", made.preview ? "quick preview" : "",
                   made.keep_duration ? "real duration" : ""].filter(Boolean).join(" · ");
  box.innerHTML = `
    <div class="remake-title">This video</div>
    <div class="note" style="margin:2px 0 10px">${esc(info.title)}${made.name ? ` (${esc(made.name)})` : ""} · ${esc(options)}
      ${info.source === "guessed" ? "<br><i>Worked out from the file name and footage (older video).</i>" : ""}</div>
    <div class="buttons">
      <button class="btn" id="rv-same" ${info.has_plan ? "" : "disabled title=\"This video's footage plan is missing\""}>${ICON.again} Same footage</button>
      <button class="btn" id="rv-edit">${ICON.play} Open in Make</button>
      <button class="btn wide" id="rv-lines">${ICON.folder} Check lines &amp; verses in the library</button>
    </div>
    <div class="note">Same footage re-renders it with the same clips, cut and options, but the
      current text from chapter.csv (e.g. after updating the Arabic). Open in Make lets you change things first.</div>`;
  $("#rv-same").addEventListener("click", (e) => attempt(async () => {
    const job = await api("/api/make", { body: {
      rid: info.rid, first: made.first, last: made.last, name: made.name, account: made.account,
      continuous: made.continuous, preview: made.preview, keep_duration: made.keep_duration, plan: path } });
    toast(`Remaking with the same footage: ${job.title}`, "good");
    close(); pollJobs();
  }, e.currentTarget));
  $("#rv-lines").addEventListener("click", () => {
    close();
    S.lib.rid = info.rid; S.lib.detail = null; S.lib.tab = "lines"; S.lib.filter = "";
    S.lib.focus = { rid: info.rid, first: info.made.first, last: info.made.last };
    go("library");
  });
  $("#rv-edit").addEventListener("click", async () => {
    close();
    if (made.account && made.account !== S.account) {
      S.account = made.account; store.set("account", S.account); $("#account").value = S.account;
      await loadLibrary();
    }
    Object.assign(S.make, {
      reciter: info.reciter, rid: info.rid,
      video: info.video_index, verses: info.video_index == null ? info.verses : "",
      continuous: made.continuous, preview: made.preview, keepDuration: made.keep_duration,
      reuse: info.has_plan ? { path, rid: info.rid, video: info.video_index,
                               verses: info.video_index == null ? info.verses : "", on: true } : null,
    });
    go("make");
  });
}

/* ------------------------------------------------------------------ made videos */

async function renderVideos(view) {
  view.innerHTML = `<div class="view-head"><div><h1>Made videos</h1></div>
    <p>Everything in the output folder, newest first. Click one to watch, upload or delete it.</p></div>
    <div class="panel"><div class="recent-list" id="recent"><div class="empty"><span class="spin" style="display:inline-block"></span></div></div></div>`;
  const videos = await api("/api/videos");
  $("#recent").innerHTML = videos.map((v, i) => `
    <button class="recent-item" data-i="${i}">
      <span class="cap">${esc(v.caption)}</span><span class="when">${esc(v.account)}, ${ago(v.made)}, ${(v.size / 1048576).toFixed(1)} MB</span>
    </button>`).join("") || `<div class="empty">No videos yet.</div>`;
  $$("#recent .recent-item").forEach((b) => b.addEventListener("click", () => {
    const v = videos[+b.dataset.i];
    openReview({ path: v.path, caption: v.caption, title: v.caption });
  }));
}

/* ------------------------------------------------------------------ library */

function renderLibrary(view) {
  view.innerHTML = `
    <div class="view-head"><div><h1>Library</h1></div>
      <p>Every recitation folder. Fix the lines and markers, list the cuts, and check everything is in order.</p>
      <div class="spacer"></div>
      <button class="btn" id="b-arabicall">Update all Arabic</button>
      <button class="btn" id="b-checkall">Check everything</button>
      <button class="btn primary" id="b-new">${ICON.plus} New recitation</button></div>
    <div class="lib-grid">
      <div class="panel lib-list">
        <div class="col-search"><div class="search">${ICON.search}<input class="input" id="f-lib" placeholder="Search reciter or surah" value="${esc(S.lib.filter)}"></div></div>
        <div class="list" id="l-lib"></div>
      </div>
      <div class="panel" id="detail"><div class="empty" style="padding:80px">Choose a recitation on the left</div></div>
    </div>`;
  const draw = () => {
    const q = S.lib.filter.toLowerCase().replace(/[^a-z0-9]/g, "");
    const list = S.library.filter((r) => !q || `${r.reciter}${r.folder}`.toLowerCase().replace(/[^a-z0-9]/g, "").includes(q));
    let html = "", last = null;
    for (const r of list) {
      if (r.reciter !== last) { html += `<div class="reciter-group">${esc(r.reciter)}</div>`; last = r.reciter; }
      const state = r.problem ? "problem" : r.ready ? "ready" : r.has_lines ? "markers" : "";
      html += `<button class="item ${r.id === S.lib.rid ? "active" : ""}" data-id="${esc(r.id)}"><span class="dot ${state}"></span>
        <span class="main-text"><span class="title">${esc(r.folder)}</span></span><span class="ar-name">${esc(r.arabic_name)}</span></button>`;
    }
    $("#l-lib").innerHTML = html || `<div class="empty">Nothing matches.</div>`;
    $$("#l-lib .item").forEach((b) => b.addEventListener("click", () => selectRecitation(b.dataset.id)));
  };
  $("#f-lib").addEventListener("input", (e) => { S.lib.filter = e.target.value; draw(); });
  draw();
  const active = $("#l-lib .item.active");
  if (active) active.scrollIntoView({ block: "center" });
  $("#b-new").addEventListener("click", newRecitationDialog);
  $("#b-arabicall").addEventListener("click", openUpdateAllArabic);
  $("#b-checkall").addEventListener("click", (e) => attempt(async () => {
    const reports = await api("/api/check", { body: {} });
    showCheckReports(reports, true);
  }, e.currentTarget));
  if (S.lib.rid) selectRecitation(S.lib.rid, true);
}

async function selectRecitation(rid, keep = false) {
  if (S.lib.dirty && rid !== S.lib.rid && !confirm("Discard your unsaved line changes?")) return;
  if (!keep || !S.lib.detail || S.lib.detail.id !== rid) {
    S.lib.rid = rid; S.lib.dirty = false; S.lib.checks = null;
    $$("#l-lib .item").forEach((b) => b.classList.toggle("active", b.dataset.id === rid));
    try { setDetail(await api(`/api/recitation?r=${enc(rid)}`)); }
    catch (error) { toast(error.message, "bad"); return; }
  }
  drawDetail();
}

function setDetail(detail) {
  S.lib.detail = detail;
  S.lib.languages = detail.languages.slice();
  S.lib.rows = detail.rows.map((r) => ({ verse: r.verse, ar: r.ar, translations: { ...r.translations } }));
  S.lib.videos = JSON.parse(JSON.stringify(detail.videos_file));
  S.lib.dirty = false;
}

function drawDetail() {
  const d = S.lib.detail;
  const box = $("#detail");
  if (!d || !box) return;
  const ready = d.has_lines && d.has_markers;
  const libItem = S.library.find((r) => r.id === d.id);
  box.innerHTML = `
    <div class="detail-head">
      <div class="titles"><div class="ar">${esc(libItem ? libItem.arabic_name : "")}</div>
        <h2>${esc(d.folder)}</h2><div class="meta">${esc(d.reciter)} · ${esc(d.audio || "no audio file!")}</div></div>
      ${ready ? `<button class="btn" id="d-make">${ICON.play} Make</button>` : ""}
    </div>
    <div class="file-bar">
      <span class="lbl">Files</span>
      <button class="btn small" data-open="folder" title="Open the folder in Explorer">${ICON.folder} Folder</button>
      ${d.has_lines ? `<button class="btn small ghost" data-open="lines" title="Open chapter.csv in its own app">chapter.csv</button>` : ""}
      ${d.has_markers ? `<button class="btn small ghost" data-open="markers" title="Open the markers (timestamps)">Markers.csv</button>` : ""}
      ${d.audio ? `<button class="btn small ghost" data-open="audio" title="Open the audio, e.g. in Audition to add markers">Audio</button>` : ""}
      <span class="grow"></span>
      <button class="btn small ghost" id="d-reload" title="Read the files again after changing them outside the app">${ICON.again} Reload files</button>
    </div>
    <div class="tabs">
      ${["lines", "videos", "check"].map((t) => `<button data-tab="${t}" class="${S.lib.tab === t ? "active" : ""}">${{ lines: "Lines & markers", videos: "Videos", check: "Check" }[t]}</button>`).join("")}
    </div>
    <div class="tab-body" id="tab"></div>`;
  $$(".tabs button", box).forEach((b) => b.addEventListener("click", () => {
    if (S.lib.tab === "lines" && S.lib.dirty && b.dataset.tab !== "lines" && !confirm("Discard your unsaved line changes?")) return;
    if (b.dataset.tab !== "lines" && S.lib.dirty) setDetail(S.lib.detail);
    S.lib.tab = b.dataset.tab; drawDetail();
  }));
  $$("[data-open]", box).forEach((b) => b.addEventListener("click", () => openRecitation(d.id, b.dataset.open, b)));
  $("#d-reload").addEventListener("click", (e) => {
    if (S.lib.dirty && !confirm("Discard your unsaved line changes and read the files again?")) return;
    attempt(async () => {
      setDetail(await api(`/api/recitation?r=${enc(d.id)}`));
      await loadLibrary(); drawDetail(); toast("Files read again", "good");
    }, e.currentTarget);
  });
  const make = $("#d-make");
  if (make) make.addEventListener("click", () => {
    S.make.reciter = d.reciter; S.make.rid = d.id; S.make.video = libItem && libItem.videos.length ? 0 : null; S.make.verses = "";
    go("make");
  });
  ({ lines: drawLines, videos: drawVideosEditor, check: drawCheck })[S.lib.tab]($("#tab"));
}

/* -- lines & markers */

const audio = new Audio();
let stopAt = null, playingRow = null;
audio.addEventListener("timeupdate", () => { if (stopAt != null && audio.currentTime >= stopAt) { audio.pause(); stopAt = null; markPlaying(null); } });
function markPlaying(i) { playingRow = i; $$(".lines tbody tr").forEach((tr, n) => tr.classList.toggle("playing", n === i)); }

function drawLines(tab) {
  const d = S.lib.detail;
  if (!d.has_lines) {
    tab.innerHTML = `<div class="callout">This folder has no chapter.csv yet. Fetch the Arabic and the translations to start, then split them into lines here.</div>
      <button class="btn primary" id="d-init">Fetch the text</button>`;
    $("#d-init").addEventListener("click", (e) => attempt(async () => {
      const res = await api("/api/recitation/init", { body: { r: d.id } });
      res.messages.forEach((m) => toast(m, "good"));
      setDetail(res.detail); await loadLibrary(); drawDetail();
    }, e.currentTarget));
    return;
  }
  const rows = S.lib.rows, markers = d.markers, langs = S.lib.languages;
  const expected = rows.length + 1;
  let status;
  if (!d.has_markers) status = `<div class="callout">No Markers.csv yet: place a marker at the start of every line in Adobe Audition, plus one at the end, and export them into this folder.</div>`;
  else if (markers.length === expected || markers.length === rows.length) status = `<div class="callout ok">${markers.length} markers for ${rows.length} lines: they line up.</div>`;
  else if (markers.length > expected) status = `<div class="callout bad">${markers.length} markers but ${rows.length} lines: split lines until there are ${markers.length - 1} (one per marker, plus the end marker).</div>`;
  else status = `<div class="callout">${markers.length} markers for ${rows.length} lines: lines ${markers.length} onwards have no timing yet.</div>`;

  if (d.old_arabic) status += `<div class="callout"><span style="flex:1">${d.old_arabic} line${d.old_arabic === 1 ? " uses" : "s use"}
    the older Arabic spelling. Compare it with the current text, split the same way as your lines, then replace every line at once.</span>
    <button class="btn small primary" id="l-arabic">Compare &amp; update Arabic</button></div>`;

  tab.innerHTML = `${status}
    <div class="toolbar">
      <button class="btn small" id="l-add">${ICON.plus} Add line</button>
      <button class="btn small" id="l-number" title="Fill in the verse column by matching the Qur'an text">Auto-number verses</button>
      ${(d.missing_languages || []).map((l) => `<button class="btn small" data-addlang="${esc(l)}" title="Add the ${esc(l)} translation column">${ICON.plus} ${esc(l)} translation</button>`).join("")}
      <span class="grow"></span>
      <span class="badge ${S.lib.dirty ? "amber" : ""}" id="l-state">${S.lib.dirty ? "unsaved changes" : "saved"}</span>
      <button class="btn small ghost" id="l-discard" ${S.lib.dirty ? "" : "disabled"}>Discard</button>
      <button class="btn primary small" id="l-save" ${S.lib.dirty ? "" : "disabled"}>Save chapter.csv</button>
    </div>
    <table class="lines">
      <colgroup><col style="width:92px"><col>${langs.map(() => "<col>").join("")}<col style="width:70px"></colgroup>
      <thead><tr><th>Line</th><th>Arabic</th>${langs.map((l) => `<th>${esc(l)}</th>`).join("")}<th></th></tr></thead>
      <tbody>${rows.map((row, i) => `
        <tr class="${row.verse ? "starts" : ""} ${i >= markers.length ? "untimed" : ""}" data-i="${i}">
          <td class="meta-cell"><span class="n">${i + 1}</span><span class="t" title="Marker time">${markers[i] ? esc(markers[i].label) : "no marker"}</span>
            <input class="input v" data-f="verse" value="${esc(row.verse)}" placeholder="verse" title="Verse number (only on the first line of a verse)"></td>
          <td><textarea class="ar" data-f="ar" rows="1">${esc(row.ar)}</textarea></td>
          ${langs.map((l) => `<td><textarea data-l="${esc(l)}" rows="1">${esc(row.translations[l] || "")}</textarea></td>`).join("")}
          <td class="acts"><div class="grid">
            <button class="icon-btn" data-a="play" title="Play this line" ${markers[i] ? "" : "disabled"}>${ICON.play}</button>
            <button class="icon-btn" data-a="split" title="Split: copy this line below">${ICON.split}</button>
            <button class="icon-btn" data-a="up" title="Move up">${ICON.up}</button>
            <button class="icon-btn" data-a="down" title="Move down">${ICON.down}</button>
            <button class="icon-btn" data-a="del" title="Delete line">${ICON.trash}</button>
          </div></td>
        </tr>`).join("")}
      </tbody>
    </table>
    ${d.has_markers && markers.length > rows.length ? `<div class="empty">End marker: ${esc(markers[rows.length].label)}</div>` : ""}`;

  // Coming from a video's review: scroll to that video's lines and highlight them.
  const focus = S.lib.focus;
  if (focus && focus.rid === d.id) {
    S.lib.focus = null;
    let verse = null;
    const trs = $$(".lines tbody tr", tab);
    const inVideo = rows.map((row) => {
      const m = /(\d+)\s*$/.exec(row.verse || "");
      if (m && row.verse) verse = +m[1];
      return verse != null && verse >= focus.first && verse <= focus.last;
    });
    inVideo.forEach((yes, i) => { if (yes && trs[i]) trs[i].classList.add("focus"); });
    const firstRow = trs[inVideo.indexOf(true)];
    if (firstRow) setTimeout(() => firstRow.scrollIntoView({ block: "center", behavior: "smooth" }), 80);
  }

  const dirty = () => {
    S.lib.dirty = true;
    $("#l-state").textContent = "unsaved changes"; $("#l-state").className = "badge amber";
    $("#l-save").disabled = false; $("#l-discard").disabled = false;
  };
  const grow = (t) => { t.style.height = "auto"; t.style.height = `${t.scrollHeight + 2}px`; };
  $$(".lines textarea", tab).forEach((t) => { grow(t); t.addEventListener("input", () => grow(t)); });
  $$(".lines tbody tr", tab).forEach((tr) => {
    const i = +tr.dataset.i;
    $$("[data-f]", tr).forEach((f) => f.addEventListener("input", () => { rows[i][f.dataset.f] = f.value; dirty(); }));
    $$("[data-l]", tr).forEach((f) => f.addEventListener("input", () => { rows[i].translations[f.dataset.l] = f.value; dirty(); }));
    $$("[data-a]", tr).forEach((b) => b.addEventListener("click", () => {
      const a = b.dataset.a;
      if (a === "play") {
        audio.src = `/media/audio?r=${enc(d.id)}`;
        const start = markers[i].start, end = markers[i + 1] ? (markers[i + 1].gap ?? markers[i + 1].start) : null;
        const go = () => { audio.currentTime = start; stopAt = end; audio.play(); markPlaying(i); };
        if (audio.readyState >= 1 && audio.src.endsWith(enc(d.id))) go(); else audio.addEventListener("loadedmetadata", go, { once: true });
        return;
      }
      if (a === "split") rows.splice(i + 1, 0, { verse: "", ar: rows[i].ar, translations: { ...rows[i].translations } });
      if (a === "up" && i > 0) [rows[i - 1], rows[i]] = [rows[i], rows[i - 1]];
      if (a === "down" && i < rows.length - 1) [rows[i + 1], rows[i]] = [rows[i], rows[i + 1]];
      if (a === "del") rows.splice(i, 1);
      S.lib.dirty = true; drawLines(tab);
      if (a === "split") { const next = $$(".lines tbody tr", tab)[i + 1]; if (next) $("textarea", next).focus(); }
    }));
  });
  $("#l-add").addEventListener("click", () => { rows.push({ verse: "", ar: "", translations: Object.fromEntries(langs.map((l) => [l, ""])) }); S.lib.dirty = true; drawLines(tab); });
  $("#l-discard").addEventListener("click", () => { setDetail(S.lib.detail); drawLines(tab); });
  $("#l-save").addEventListener("click", (e) => attempt(async () => {
    setDetail(await api("/api/recitation/lines", { body: { r: d.id, languages: langs, rows } }));
    toast("chapter.csv saved", "good"); await loadLibrary(); drawDetail();
  }, e.currentTarget));
  const arabicButton = $("#l-arabic");
  if (arabicButton) arabicButton.addEventListener("click", (e) => attempt(async () => {
    if (S.lib.dirty) {
      if (!confirm("Save your changes first, then get the new Arabic text?")) return;
      setDetail(await api("/api/recitation/lines", { body: { r: d.id, languages: langs, rows } }));
    }
    openArabicCompare(S.lib.detail, await api(`/api/recitation/arabic?r=${enc(d.id)}`));
  }, e.currentTarget));
  $$("[data-addlang]", tab).forEach((b) => b.addEventListener("click", (e) => attempt(async () => {
    if (S.lib.dirty && !confirm("Adding a translation saves the file as it is on disk; your unsaved changes would be lost. Continue?")) return;
    const res = await api("/api/recitation/translation", { body: { r: d.id, language: b.dataset.addlang } });
    setDetail(res.detail); toast(res.message, "good"); drawDetail();
  }, e.currentTarget)));
  $("#l-number").addEventListener("click", (e) => attempt(async () => {
    if (S.lib.dirty) {
      if (!confirm("Save your changes first, then number the verses?")) return;
      setDetail(await api("/api/recitation/lines", { body: { r: d.id, languages: langs, rows } }));
    }
    const res = await api("/api/recitation/number", { body: { r: d.id } });
    setDetail(res.detail); toast(res.message, "good"); drawDetail();
  }, e.currentTarget));
}

/* -- updating the Arabic of every recitation */

async function openUpdateAllArabic() {
  if (S.lib.dirty && !confirm("You have unsaved changes in the line editor. Continue without saving them?")) return;
  const modal = $("#modal");
  modal.innerHTML = `<div class="overlay"><div class="panel dialog all-arabic">
    <h2>Older Arabic text</h2>
    <div class="empty"><span class="spin" style="display:inline-block"></span><br>Checking every recitation…</div></div></div>`;
  let data;
  try { data = await api("/api/arabic/old"); }
  catch (error) { modal.innerHTML = ""; toast(error.message, "bad"); return; }
  const list = data.recitations;
  const lines = list.reduce((n, r) => n + r.outdated, 0);
  const checks = list.reduce((n, r) => n + r.check, 0);
  modal.innerHTML = `<div class="overlay"><div class="panel dialog all-arabic">
    
    <h2>${list.length ? `${list.length} recitation${list.length === 1 ? "" : "s"} with older text` : "Everything is up to date"}</h2>
    <p>${list.length ? `${lines} lines use the older spelling${checks ? `; <b>${checks}</b> matched less well and are worth a look (use Compare)` : ""}.
      Every line gets the current Uthmani text, split exactly like your lines. Each file keeps a copy as chapter.csv.bak.` :
      "Every recitation already uses the current Arabic text."}</p>
    ${data.problems.length ? `<div class="callout bad" style="display:block">${data.problems.length} couldn't be checked:
      ${data.problems.map((p) => `<div>${esc(p.title)}: ${esc(p.problem)}</div>`).join("")}</div>` : ""}
    <div class="all-list">${list.map((r) => `
      <div class="all-row" data-id="${esc(r.id)}">
        <div class="main-text"><span class="title">${esc(r.folder)}</span><span class="meta">${esc(r.reciter)}</span></div>
        <span class="badge">${r.outdated} of ${r.lines} lines old</span>
        ${r.check ? `<span class="badge amber">${r.check} to check</span>` : ""}
        <button class="btn small ghost" data-compare>Compare</button>
      </div>`).join("")}</div>
    <div class="end"><span class="grow"></span>
      <button class="btn ghost" id="aa-cancel">${list.length ? "Cancel" : "Close"}</button>
      ${list.length ? `<button class="btn primary" id="aa-apply">Update all ${list.length} recitations</button>` : ""}
    </div></div></div>`;
  const close = () => { modal.innerHTML = ""; };
  $("#aa-cancel").addEventListener("click", close);
  $$(".all-row [data-compare]", modal).forEach((b) => b.addEventListener("click", (e) => attempt(async () => {
    const rid = b.closest(".all-row").dataset.id;
    const [detail, proposals] = await Promise.all([api(`/api/recitation?r=${enc(rid)}`), api(`/api/recitation/arabic?r=${enc(rid)}`)]);
    S.lib.rid = rid; setDetail(detail);
    openArabicCompare(detail, proposals);
  }, e.currentTarget)));
  const apply = $("#aa-apply");
  if (apply) apply.addEventListener("click", (e) => attempt(async () => {
    if (!confirm(`Update the Arabic of all ${list.length} recitations? Each keeps its old file as chapter.csv.bak.`)) return;
    apply.innerHTML = '<span class="spin"></span> Updating…';
    const result = await api("/api/arabic/update-all", { body: { ids: list.map((r) => r.id) } });
    const failed = result.results.filter((r) => r.problem);
    close();
    toast(`Updated ${result.changed} lines in ${result.updated} recitations${failed.length ? ` · ${failed.length} failed: ${failed.map((f) => f.problem).join("; ")}` : ""}`, failed.length ? "bad" : "good");
    await loadLibrary();
    if (S.lib.rid) S.lib.detail = null;
    render();
  }, e.currentTarget));
}

/* -- comparing old and new Arabic */

function openArabicCompare(d, res) {
  const items = res.proposals;
  const s = res.summary;
  const toChange = s.updated + s.check;
  const words = (list) => list.map((w) => `<span class="${w.changed ? "chg" : ""}">${esc(w.text)}</span>`).join(" ");
  const markers = d.markers || [];
  $("#modal").innerHTML = `<div class="overlay"><div class="panel dialog compare">
    <div class="compare-head">
      <div><h2>${esc(d.folder)}</h2>
        <p>${toChange} of ${items.length} lines get the current Uthmani text, split exactly like your lines.
          Words with <span class="chg-key old">different letters</span> are highlighted; changes in diacritics alone are not.
          ${s.check ? `<b>${s.check}</b> line${s.check === 1 ? "" : "s"} matched less well: marked <span class="badge amber">check</span>.` : ""}</p></div>
    </div>
    <div class="compare-list">
      <div class="crow head"><div>Line</div><div>Old</div><div></div><div>New</div></div>
      ${items.map((p) => `
      <div class="crow ${p.status}">
        <div class="cmeta"><span class="n">${p.number}</span><span class="t">${markers[p.number - 1] ? esc(markers[p.number - 1].label) : ""}</span>
          ${p.status === "check" ? `<span class="badge amber">check · ${Math.round(p.score)}%</span>` : p.status === "same" ? `<span class="badge">same</span>` : ""}</div>
        <div class="ctext old" dir="rtl">${words(p.old_words)}</div>
        <div class="carrow">→</div>
        <div class="ctext new" dir="rtl">${words(p.new_words)}</div>
      </div>`).join("")}</div>
    <div class="end">
      <span class="grow" style="color:var(--faint);font-size:13px">The current file is kept as chapter.csv.bak.</span>
      <button class="btn ghost" id="ac-cancel">Cancel</button>
      <button class="btn primary" id="ac-apply" ${toChange ? "" : "disabled"}>Replace all ${toChange} lines and save</button>
    </div></div></div>`;
  const close = () => { $("#modal").innerHTML = ""; };
  $("#ac-cancel").addEventListener("click", close);
  $("#modal .overlay").addEventListener("click", (e) => { if (e.target.classList.contains("overlay")) close(); });
  $("#ac-apply").addEventListener("click", (e) => attempt(async () => {
    const result = await api("/api/recitation/arabic", { body: { r: d.id } });
    close();
    toast(`${result.changed} lines updated · old file kept as chapter.csv.bak`, "good");
    setDetail(result.detail); await loadLibrary(); drawDetail();
  }, e.currentTarget));
}

/* -- videos.yaml */

const VIDEO_FIELDS = [
  ["verses", "Verses", "5-9"], ["name", "Name", "optional label"], ["end_offset", "End offset (s)", "0.0"], ["offset", "Line offset (s)", "-0.2"],
  ["start_offset", "Start offset (s)", "= line offset"], ["start_line", "Start line", "auto"], ["end_line", "End line", "auto"],
  ["cut_on_lines", "Footage", ""], ["background", "Own background video", "video.mp4"], ["background_start", "Background start (s)", "in sync"],
  ["background_x", "Background x (px)", "centred"],
];

function drawVideosEditor(tab) {
  const v = S.lib.videos;
  const select = (value, attrs) => `<select class="select" ${attrs}>
      <option value="" ${value == null || value === "" ? "selected" : ""}>Account default</option>
      <option value="true" ${value === true ? "selected" : ""}>New clip every line</option>
      <option value="false" ${value === false ? "selected" : ""}>Continuous</option></select>`;
  tab.innerHTML = `
    <div class="toolbar"><span class="grow" style="color:var(--muted)">One card per video. An empty list makes one video of the whole recitation.</span>
      <button class="btn small" id="v-add">${ICON.plus} Add video</button>
      <button class="btn primary small" id="v-save">Save videos.yaml</button></div>
    <div class="panel vcard">
      <div class="vhead"><span class="badge gold">All videos</span><span style="color:var(--faint);font-size:13px">Defaults for every video below</span></div>
      <div class="fields">
        <label>Reciter name shown<input class="input" data-top="reciter" value="${esc(v.top.reciter ?? "")}" placeholder="folder name"></label>
        <label>Audio file<input class="input" data-top="audio" value="${esc(v.top.audio ?? "")}" placeholder="audio.mp3"></label>
        <label>End offset (s)<input class="input" data-top="end_offset" value="${esc(v.top.end_offset ?? "")}" placeholder="0.0"></label>
        <label>Footage${select(v.top.cut_on_lines, 'data-top="cut_on_lines"')}</label>
      </div>
    </div>
    ${v.videos.map((video, i) => `
      <div class="panel vcard" data-i="${i}">
        <div class="vhead"><span class="num">${i + 1}</span><span class="badge">${esc(video.verses ?? "")}${video.name ? ` · ${esc(video.name)}` : ""}</span>
          <span style="flex:1"></span><button class="icon-btn" data-del title="Remove this video">${ICON.trash}</button></div>
        <div class="fields">${VIDEO_FIELDS.map(([key, label, ph]) => key === "cut_on_lines"
          ? `<label>${label}${select(video[key], `data-k="${key}"`)}</label>`
          : `<label class="${key === "background" ? "span2" : ""}">${label}<input class="input" data-k="${key}" value="${esc(video[key] ?? "")}" placeholder="${esc(ph)}"></label>`).join("")}</div>
      </div>`).join("")}`;
  const parseSelect = (value) => (value === "" ? null : value === "true");
  $$("[data-top]", tab).forEach((f) => f.addEventListener("input", () => { v.top[f.dataset.top] = f.tagName === "SELECT" ? parseSelect(f.value) : f.value; }));
  $$(".vcard[data-i]", tab).forEach((card) => {
    const video = v.videos[+card.dataset.i];
    $$("[data-k]", card).forEach((f) => f.addEventListener(f.tagName === "SELECT" ? "change" : "input", () => {
      video[f.dataset.k] = f.tagName === "SELECT" ? parseSelect(f.value) : f.value;
    }));
    $("[data-del]", card).addEventListener("click", () => { v.videos.splice(+card.dataset.i, 1); drawVideosEditor(tab); });
  });
  $("#v-add").addEventListener("click", () => { v.videos.push({ verses: "" }); drawVideosEditor(tab); });
  $("#v-save").addEventListener("click", (e) => attempt(async () => {
    setDetail(await api("/api/recitation/videos", { body: { r: S.lib.detail.id, top: v.top, videos: v.videos } }));
    toast("videos.yaml saved", "good"); await loadLibrary(); drawDetail();
  }, e.currentTarget));
}

/* -- check */

function drawCheck(tab) {
  tab.innerHTML = `<div class="toolbar"><button class="btn small" id="c-run">Run checks</button>
    <button class="btn small" id="c-text" title="Also compare every line with the Qur'an text">Run with text comparison</button></div><div id="c-out"></div>`;
  const run = (text, button) => attempt(async () => {
    const reports = await api("/api/check", { body: { r: S.lib.detail.id, text } });
    S.lib.checks = reports; showReports($("#c-out"), reports);
  }, button);
  $("#c-run").addEventListener("click", (e) => run(false, e.currentTarget));
  $("#c-text").addEventListener("click", (e) => run(true, e.currentTarget));
  if (S.lib.checks) showReports($("#c-out"), S.lib.checks);
}

function showReports(box, reports, onlyProblems = false) {
  const shown = onlyProblems ? reports.filter((r) => r.errors.length || r.warnings.length) : reports;
  box.innerHTML = shown.map((r) => `
    <div class="callout ${r.errors.length ? "bad" : r.warnings.length || (r.missing || []).length ? "" : "ok"}" style="display:block">
      <b>${esc(r.title)}</b>
      ${r.errors.length || r.warnings.length || (r.missing || []).length ? `<ul style="margin:8px 0 0;padding-left:18px">${r.errors.map((e) => `<li>${esc(e)}</li>`).join("")}${r.warnings.map((w) => `<li style="opacity:.85">${esc(w)}</li>`).join("")}${(r.missing || []).map((m) => `<li style="opacity:.7">To add: ${esc(m)}</li>`).join("")}</ul>` : " · all good"}
    </div>`).join("") || `<div class="callout ok">All ${reports.length} recitations are in order.</div>`;
}

function showCheckReports(reports) {
  const errors = reports.filter((r) => r.errors.length).length;
  const waiting = reports.filter((r) => (r.missing || []).length).length;
  $("#modal").innerHTML = `<div class="overlay"><div class="panel dialog" style="width:760px;max-height:86vh;overflow:auto">
    <h2>Check results</h2><p>${reports.length} recitations · ${errors} with errors${waiting ? ` · ${waiting} still need audio or footage you add yourself` : ""}</p><div id="all-out"></div>
    <div class="end"><button class="btn" id="x-close">Close</button></div></div></div>`;
  showReports($("#all-out"), reports, true);
  $("#x-close").addEventListener("click", () => { $("#modal").innerHTML = ""; });
}

/* -- new recitation */

function newRecitationDialog() {
  $("#modal").innerHTML = `<div class="overlay"><form class="panel dialog" id="nr">
    <h2>New recitation</h2><p>Creates the folder, copies the audio and fetches the Arabic and translations. Then split the lines and add markers.</p>
    <div class="form">
      <label>Reciter<input class="input" name="reciter" required placeholder="e.g. Fatih Seferagic, or Unknown" list="reciter-names"></label>
      <datalist id="reciter-names">${reciters().map((r) => `<option value="${esc(r.name)}">`).join("")}</datalist>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
        <label>Surah (number or name)<input class="input" name="chapter" required placeholder="67 or mulk"></label>
        <label>Verses in the audio<input class="input" name="verses" required placeholder="1-30"></label>
      </div>
      <label>Audio file<input class="input" type="file" name="audio" accept="audio/*,.mp3,.wav,.m4a,.flac"></label>
    </div>
    <div class="end"><button type="button" class="btn ghost" id="nr-cancel">Cancel</button><button class="btn primary" id="nr-ok">Create</button></div>
  </form></div>`;
  $("#nr-cancel").addEventListener("click", () => { $("#modal").innerHTML = ""; });
  $("#nr").addEventListener("submit", (e) => {
    e.preventDefault();
    attempt(async () => {
      const detail = await api("/api/recitation/new", { body: new FormData(e.target) });
      $("#modal").innerHTML = "";
      toast(`Created ${detail.reciter} / ${detail.folder}`, "good");
      await loadLibrary();
      S.lib.rid = detail.id; S.lib.tab = "lines"; setDetail(detail);
      go("library");
    }, $("#nr-ok"));
  });
}

/* ------------------------------------------------------------------ random history */

async function renderStats(view) {
  view.innerHTML = `<div class="view-head"><div><h1>Random history</h1></div>
    <p>How often each video was made for <b>${esc(S.account)}</b>. Videos made less often are more likely to be picked by "Make a random video".</p>
    <div class="spacer"></div><button class="btn" id="s-undo">${ICON.again} Undo last count</button></div>
    <div id="s-body"><div class="empty"><span class="spin" style="display:inline-block"></span></div></div>`;
  const data = await api(`/api/stats?account=${enc(S.account)}`);
  const maxChance = Math.max(...data.buckets.map((b) => b.chance), 0.0001);
  $("#s-body").innerHTML = `
    <div class="stat-cards">
      <div class="panel stat"><div class="v">${data.total}</div><div class="k">videos</div></div>
      <div class="panel stat"><div class="v">${data.made}</div><div class="k">times made</div></div>
      <div class="panel stat"><div class="v">${data.never}</div><div class="k">never made${data.excluded ? ` (${data.excluded} more set to never pick)` : ""}</div></div>
    </div>
    <div class="panel" style="margin-bottom:22px"><div class="panel-head"><h3>Chance of the next pick</h3></div>
      <div class="buckets">${data.buckets.map((b) => `
        <div class="bucket"><span class="lbl">made ${b.count}×</span><span class="track"><i style="width:${(b.chance / maxChance) * 100}%"></i></span>
        <span class="info">${b.videos} video${b.videos === 1 ? "" : "s"} · ${(b.chance * 100).toFixed(b.chance < 0.01 ? 2 : 0)}%</span></div>`).join("")}</div></div>
    <div class="panel"><div class="panel-head"><h3>Every video</h3><span class="count"></span></div>
      <div class="col-search"><div class="search">${ICON.search}<input class="input" id="s-filter" placeholder="Search" value="${esc(S.stats.filter)}"></div></div>
      <table class="stat-table" id="s-table"></table></div>`;
  const drawTable = () => {
    const q = S.stats.filter.toLowerCase();
    const items = data.items.filter((i) => !q || i.key.toLowerCase().includes(q))
      .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key)).slice(0, 300);
    $("#s-table").innerHTML = items.map((i) => `<tr data-key="${esc(i.key)}" class="${i.never ? "never" : ""}">
      <td class="cnt">${i.count}×</td>
      <td><div>${esc(i.surah)} <span style="color:var(--muted)">${i.chapter}:${esc(i.label)}</span>${i.name ? ` <span class="badge">${esc(i.name)}</span>` : ""}</div><div style="color:var(--faint);font-size:12.5px">${esc(i.reciter)}</div></td>
      <td class="chance">${i.never ? "0%" : `${(i.chance * 100).toFixed(2)}%`}</td>
      <td style="width:150px;text-align:right"><button class="btn small ${i.never ? "danger" : "ghost"}" data-never="${i.never ? 0 : 1}"
        title="${i.never ? "Let random picks choose this video again" : "Never pick this video at random (all accounts); you can still make it yourself"}">${i.never ? "Never pick ✓" : "Never pick"}</button></td>
      <td style="width:120px;text-align:right;white-space:nowrap"><button class="icon-btn" data-d="-1" title="Count one less" ${i.count ? "" : "disabled"}>−</button><button class="icon-btn" data-d="1" title="Count one more">+</button></td>
    </tr>`).join("");
    $$("#s-table [data-d]").forEach((b) => b.addEventListener("click", (e) => attempt(async () => {
      const key = b.closest("tr").dataset.key;
      await api("/api/count", { body: { account: S.account, key, delta: +b.dataset.d } });
      await loadLibrary(); renderStats(view);
    }, e.currentTarget)));
  };
  $("#s-table").addEventListener("click", (e) => {
    const b = e.target.closest("[data-never]");
    if (!b) return;
    attempt(async () => {
      const key = b.closest("tr").dataset.key;
      await api("/api/never", { body: { key, never: b.dataset.never === "1" } });
      toast(b.dataset.never === "1" ? "Never picked at random any more (all accounts)" : "Can be picked at random again", "good");
      await loadLibrary(); renderStats(view);
    }, b);
  });
  $("#s-filter").addEventListener("input", (e) => { S.stats.filter = e.target.value; drawTable(); });
  drawTable();
  $("#s-undo").addEventListener("click", (e) => attempt(async () => {
    const res = await api("/api/count/undo", { body: {} });
    toast(res.undone ? `Took back one count of ${res.undone.key} (${res.undone.account})` : "Nothing to undo", res.undone ? "good" : "");
    await loadLibrary(); renderStats(view);
  }, e.currentTarget));
}

/* ------------------------------------------------------------------ background clips (harvest) */

/* Filter sliders. `scale` turns the setting into the number shown (motion x100). */
const TUNING = [
  { key: "min_motion", label: "Least motion", min: 0, max: 0.03, step: 0.0005, scale: 100, unit: "", hint: "Higher keeps only clearly moving shots" },
  { key: "people_threshold", label: "People filter", min: 0.02, max: 0.6, step: 0.005, scale: 1, unit: "", hint: "Judges each part of the picture as a whole; lower is stricter" },
  { key: "detector_threshold", label: "Person detector", min: 0.2, max: 0.9, step: 0.01, scale: 1, unit: "", hint: "Finds single (also small, distant) people and animals; lower is stricter" },
  { key: "min_length", label: "Shortest clip", min: 0.5, max: 8, step: 0.1, scale: 1, unit: "s", hint: "" },
  { key: "max_length", label: "Longest clip", min: 2, max: 30, step: 0.5, scale: 1, unit: "s", hint: "Longer stretches are split" },
];
const roundTo = (v, step) => +(Math.round(v / step) * step).toFixed(6);
const TRIM_STEP = 0.04;  // about one frame
const MIN_CLIP = 0.3;    // shortest clip the trim sliders allow, in seconds
const SPEED = { min: 0.25, max: 4, step: 0.05 };  // how fast previews play (clips are always saved at 1x)
const THUMB = { min: 180, max: 640, step: 20, initial: 260 };  // smallest thumbnail width, px

S.clips = { movie: "", data: null, tuning: null, edits: {}, state: null, folder: null, name: "",
            newFolder: false, lastJob: null, speed: 1, thumb: THUMB.initial,
            ...store.get("clips", {}), data: null, edits: {}, state: null };

function saveClipsPrefs() {
  const c = S.clips;
  store.set("clips", { movie: c.movie, folder: c.folder, tuning: c.tuning, speed: c.speed, thumb: c.thumb });
}

const clampSpeed = (v) => (Number.isFinite(v) ? Math.min(Math.max(roundTo(v, 0.01), SPEED.min), SPEED.max) : 1);
const fmtSpeed = (v) => `${roundTo(v, 0.01)}×`;

const fmtTime = (s) => {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = (s % 60).toFixed(1).padStart(4, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
};

/* The kept part of the picture as fractions of the width: [left, right]. */
function cropSpan(regions, width, height) {
  if (regions === "LCR" || width <= height) return [0, 1];
  const side = height / width;
  const starts = [0, (1 - side) / 2, 1 - side];
  const chosen = [...regions].map((r) => "LCR".indexOf(r));
  return [starts[Math.min(...chosen)], starts[Math.max(...chosen)] + side];
}

function clipEdit(piece) {
  const c = S.clips, d = c.data;
  if (!c.edits[piece.id]) c.edits[piece.id] = { keep: true, start: piece.start, end: piece.end,
                                                crop: cropSpan(piece.regions, d.width, d.height), speed: c.speed };
  return c.edits[piece.id];
}

/* The narrowest crop that still fills a TikTok video, as a fraction of the width
   (an even number of pixels, like the server). */
function narrowest() {
  const d = S.clips.data, aspect = (S.clips.state && S.clips.state.aspect) || 576 / 1024;
  return Math.min(d.width, Math.ceil(d.height * aspect / 2) * 2) / d.width;
}

function cropPresets() {
  const d = S.clips.data, m = narrowest();
  const presets = [["full", "Full picture", [0, 1]]];
  if (d.width > d.height) {
    presets.push(["lc", "Left ⅔", cropSpan("LC", d.width, d.height)], ["cr", "Right ⅔", cropSpan("CR", d.width, d.height)],
                 ["l", "Left square", cropSpan("L", d.width, d.height)], ["c", "Middle square", cropSpan("C", d.width, d.height)],
                 ["r", "Right square", cropSpan("R", d.width, d.height)]);
  }
  if (m < 0.999) presets.push(["nl", "Narrowest · left", [0, m]], ["nc", "Narrowest · middle", [(1 - m) / 2, (1 + m) / 2]],
                              ["nr", "Narrowest · right", [1 - m, 1]]);
  return presets;
}

function presetOf(crop) {
  const match = cropPresets().find(([, , span]) => Math.abs(span[0] - crop[0]) < 0.002 && Math.abs(span[1] - crop[1]) < 0.002);
  return match ? match[0] : "custom";
}

function cropOptions(crop) {
  const current = presetOf(crop);
  return cropPresets().map(([id, label]) => `<option value="${id}" ${id === current ? "selected" : ""}>${label}</option>`).join("") +
    `<option value="custom" ${current === "custom" ? "selected" : ""} disabled>Custom (dragged)</option>`;
}

async function renderClips(view) {
  const c = S.clips;
  view.innerHTML = `
    <div class="view-head">
      <div><h1>Background clips</h1></div>
      <p>Find usable footage in a movie: still, dark, too short and text shots are left out, and so are people and animals (or the clip is cropped to the side without them).</p>
    </div>
    <div class="panel harvest-movie">
      <div class="panel-head"><h3>Movie</h3></div>
      <div class="movie-row">
        <input class="input" id="h-movie" placeholder="F:\\movies\\Film\\Film.mp4  (paste a path or browse)" value="${esc(c.movie)}">
        <button class="btn" id="h-browse">${ICON.folder} Browse…</button>
        <button class="btn primary" id="h-analyze">Find clips</button>
      </div>
      <div class="recent-movies" id="h-recent"></div>
      <div id="h-job"></div>
    </div>
    <div id="h-body"></div>`;

  $("#h-movie").addEventListener("change", (e) => { c.movie = e.target.value.trim().replace(/^"|"$/g, ""); saveClipsPrefs(); });
  $("#h-movie").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.target.blur(); $("#h-analyze").click(); } });
  $("#h-browse").addEventListener("click", (e) => attempt(async () => {
    const res = await api("/api/harvest/pick", { body: {} });
    if (res.path) { c.movie = res.path; $("#h-movie").value = res.path; saveClipsPrefs(); startHarvest(); }
  }, e.currentTarget));
  $("#h-analyze").addEventListener("click", (e) => {
    c.movie = $("#h-movie").value.trim().replace(/^"|"$/g, "");
    saveClipsPrefs();
    attempt(() => startHarvest(), e.currentTarget);
  });

  c.state = await api("/api/harvest/state");
  c.tuning = { ...c.state.defaults, ...(c.tuning || {}) };  // saved values win; new settings get their default
  if (!c.folder) c.folder = c.state.default_folder;
  drawRecentMovies();
  drawHarvestJob();
  if (c.state.job && c.state.job.status === "running") pollHarvest();
  else if (c.movie && c.state.recent.some((r) => samePath(r.movie, c.movie))) loadCandidates();
  else drawClipsBody();
}

const samePath = (a, b) => (a || "").replace(/\//g, "\\").toLowerCase() === (b || "").replace(/\//g, "\\").toLowerCase();
const baseName = (p) => (p || "").split(/[\\/]/).pop().replace(/\.[^.]+$/, "");

function drawRecentMovies() {
  const c = S.clips;
  const recent = (c.state && c.state.recent) || [];
  $("#h-recent").innerHTML = recent.length ? `<span class="field-label" style="margin:0 6px 0 0">Analyzed</span>` +
    recent.map((r, i) => `<button class="chip ${samePath(r.movie, c.movie) ? "active" : ""}" data-i="${i}" title="${esc(r.movie)}">
      ${esc(baseName(r.movie))}<small>${Math.round(r.duration / 60)} min</small></button>`).join("") : "";
  $$("#h-recent .chip").forEach((b) => b.addEventListener("click", () => {
    c.movie = recent[+b.dataset.i].movie; $("#h-movie").value = c.movie; c.edits = {}; saveClipsPrefs();
    drawRecentMovies(); loadCandidates();
  }));
}

async function startHarvest(reanalyze = false) {
  const c = S.clips;
  if (!c.movie) throw new Error("Choose a movie first");
  const res = await api("/api/harvest/analyze", { body: { movie: c.movie, reanalyze } });
  c.edits = {};
  if (res.ready) { c.movie = res.movie; drawRecentMovies(); return loadCandidates(); }
  c.state.job = res.job; c.data = null;
  drawClipsBody(); drawHarvestJob(); pollHarvest();
}

let harvestTimer = null;
async function pollHarvest() {
  clearTimeout(harvestTimer);
  const c = S.clips;
  let state;
  try { state = await api("/api/harvest/state"); } catch { harvestTimer = setTimeout(pollHarvest, 1500); return; }
  const before = c.state && c.state.job;
  c.state = state;
  const job = state.job;
  if (S.view !== "clips") {  // keep watching in the background, without drawing
    if (job && job.status === "running") harvestTimer = setTimeout(pollHarvest, 1500);
    else if (job && before && before.status === "running") harvestFinished(job);
    return;
  }
  drawHarvestJob();
  if (job && job.status === "running") { harvestTimer = setTimeout(pollHarvest, 700); return; }
  if (job && before && before.status === "running") harvestFinished(job);
}

function harvestFinished(job) {
  const c = S.clips;
  if (job.status === "failed") return toast(job.error, "bad");
  if (job.kind === "analyze" && job.status === "done") {
    toast(`Analyzed ${job.movie_name}`, "good");
    if (S.view === "clips") { drawRecentMovies(); if (samePath(job.movie, c.movie)) loadCandidates(); }
  }
  if (job.kind === "export" && job.result) {
    const count = job.result.count;
    toast(`${job.status === "cancelled" ? "Stopped after" : "Saved"} ${count} clip${count === 1 ? "" : "s"} in ${job.result.folder}`, "good");
    c.lastJob = job;
    if (S.view === "clips" && c.data && samePath(job.movie, c.movie)) loadCandidates();
  }
}

function drawHarvestJob() {
  const job = S.clips.state && S.clips.state.job;
  const box = $("#h-job");
  if (!box) return;
  if (!job || job.status !== "running") { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="harvest-job">
    <div class="top"><span class="spin"></span><span class="name">${job.kind === "analyze" ? "Analyzing" : "Exporting clips of"} <b>${esc(job.movie_name)}</b></span>
      ${job.cancel_requested ? "" : `<button class="btn small ghost" id="h-cancel">Cancel</button>`}</div>
    <div class="bar"><i style="width:${Math.round(job.progress * 100)}%"></i></div>
    <div class="job-stage"><span>${esc(job.stage)}</span><span>${Math.round(job.progress * 100)}%</span></div>
    ${job.kind === "analyze" ? `<div class="hint">The first look at a movie takes a while (about 5-15 minutes for a film); after that it is remembered and opens instantly.</div>` : ""}
  </div>`;
  const cancel = $("#h-cancel");
  if (cancel) cancel.addEventListener("click", (e) => attempt(async () => { await api("/api/harvest/cancel", { body: {} }); pollHarvest(); }, e.currentTarget));
}

let candidatesSeq = 0;
async function loadCandidates() {
  const c = S.clips;
  const seq = ++candidatesSeq;
  try {
    const data = await api("/api/harvest/candidates", { body: { movie: c.movie, tuning: c.tuning } });
    if (seq !== candidatesSeq) return;  // a newer request is on its way
    if (!c.data || !samePath(c.data.movie, data.movie)) c.name = data.name;
    c.data = data;
    drawClipsBody();
  } catch (error) { toast(error.message, "bad"); }
}

function drawClipsBody() {
  const c = S.clips, body = $("#h-body");
  if (!body) return;
  if (!c.data) {
    body.innerHTML = (c.state && c.state.job && c.state.job.status === "running") ? "" :
      `<div class="empty">Choose a movie, then <b>Find clips</b>.</div>`;
    return;
  }
  const d = c.data;
  body.innerHTML = `
    <div class="harvest-grid">
      <aside class="harvest-side">
        <div class="panel">
          <div class="panel-head"><h3>Filters</h3><button class="btn small ghost" id="h-reset" title="Back to the settings.yaml defaults">Reset</button></div>
          ${TUNING.map((t) => `
            <div class="slider" title="${esc(t.hint)}"><span class="lbl">${t.label}
              <span class="num-wrap"><input class="num" type="number" data-num="${t.key}" step="${roundTo(t.step * t.scale, 0.0001)}"
                min="${t.min * t.scale}" max="${t.max * t.scale}" value="${roundTo(c.tuning[t.key] * t.scale, 0.0001)}">${t.unit}</span></span>
              <input type="range" data-key="${t.key}" min="${t.min}" max="${t.max}" step="${t.step}" value="${c.tuning[t.key]}">
              ${t.hint ? `<small>${esc(t.hint)}</small>` : ""}</div>`).join("")}
          <div class="harvest-stats" id="h-stats"></div>
          <button class="btn small ghost" id="h-reanalyze" title="Look at the whole movie again (only needed after the program changed)">Analyze again</button>
        </div>
        <div class="panel speed-all">
          <div class="panel-head"><h3>Preview speed</h3><button class="btn small ghost" id="h-speed-reset" title="Play every preview at normal speed (1×)">Reset</button></div>
          <div class="slider-row"><span class="lbl">All clips
            <span class="num-wrap"><input class="num" type="number" id="h-speed-num" min="${SPEED.min}" max="${SPEED.max}" step="${SPEED.step}" value="${c.speed}">×</span></span>
            <input type="range" id="h-speed" min="${SPEED.min}" max="${SPEED.max}" step="${SPEED.step}" value="${c.speed}">
            <small>How fast the previews play, to look through clips quicker. Clips are always saved at normal speed. One clip: the × box on its card.</small></div>
        </div>
        <div class="panel export-box" id="h-export"></div>
      </aside>
      <div>
        <div class="toolbar clips-toolbar">
          <span class="grow" id="h-count"></span>
          <label class="thumb-size" title="Thumbnail size: bigger shows fewer per row">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/></svg>
            <input type="range" id="h-thumb" min="${THUMB.min}" max="${THUMB.max}" step="${THUMB.step}" value="${c.thumb}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="4" y="5" width="16" height="14" rx="1.5"/></svg>
          </label>
          <button class="btn small ghost" id="h-thumb-reset" title="Normal thumbnail size">Reset size</button>
          <button class="btn small" id="h-keep-all">Keep all</button>
          <button class="btn small" id="h-drop-all">Reject all</button>
        </div>
        <div class="clip-grid" id="h-grid" style="--thumb:${c.thumb}px"></div>
      </div>
    </div>`;

  let tuneTimer = null;
  const tune = (key, value) => {
    c.tuning[key] = value; saveClipsPrefs();
    clearTimeout(tuneTimer); tuneTimer = setTimeout(loadCandidates, 250);
  };
  $$(".slider input[type=range]").forEach((input) => input.addEventListener("input", () => {
    const t = TUNING.find((x) => x.key === input.dataset.key);
    $(`[data-num="${t.key}"]`).value = roundTo(+input.value * t.scale, 0.0001);
    tune(t.key, +input.value);
  }));
  $$(".slider .num").forEach((input) => input.addEventListener("change", () => {
    const t = TUNING.find((x) => x.key === input.dataset.num);
    let value = +input.value / t.scale;
    if (!Number.isFinite(value)) value = c.tuning[t.key];
    value = Math.min(Math.max(value, 0), t.key === "people_threshold" ? 1 : 1e6);  // typed values may go past the slider
    input.value = roundTo(value * t.scale, 0.0001);
    $(`[data-key="${t.key}"]`).value = value;
    tune(t.key, value);
  }));
  $("#h-reset").addEventListener("click", () => { c.tuning = { ...c.state.defaults }; saveClipsPrefs(); loadCandidates(); });
  $("#h-reanalyze").addEventListener("click", (e) => {
    if (confirm(`Analyze ${d.name} again? This takes as long as the first time.`)) attempt(() => startHarvest(true), e.currentTarget);
  });
  $("#h-keep-all").addEventListener("click", () => { d.pieces.forEach((p) => { clipEdit(p).keep = true; }); drawClipGrid(); });
  $("#h-drop-all").addEventListener("click", () => { d.pieces.forEach((p) => { clipEdit(p).keep = false; }); drawClipGrid(); });
  const setThumb = (value) => {
    c.thumb = value; $("#h-thumb").value = value;
    $("#h-grid").style.setProperty("--thumb", `${c.thumb}px`); saveClipsPrefs();
  };
  $("#h-thumb").addEventListener("input", (ev) => setThumb(+ev.target.value));
  $("#h-thumb-reset").addEventListener("click", () => setThumb(THUMB.initial));
  let speedTimer = null;
  const speedAll = (value, from) => {
    c.speed = clampSpeed(value);
    if (from !== "num") $("#h-speed-num").value = c.speed;
    if (from !== "range") $("#h-speed").value = c.speed;
    d.pieces.forEach((p) => { clipEdit(p).speed = c.speed; });
    saveClipsPrefs();
    // Update the cards in place (redrawing would restart every preview).
    clearTimeout(speedTimer);
    speedTimer = setTimeout(() => $$("#h-grid .clip-card").forEach((card) => card.setSpeed && card.setSpeed(c.speed)), 60);
  };
  $("#h-speed").addEventListener("input", (ev) => speedAll(+ev.target.value, "range"));
  $("#h-speed-reset").addEventListener("click", () => speedAll(1));
  $("#h-speed-num").addEventListener("change", (ev) => { speedAll(+ev.target.value, "num"); ev.target.value = c.speed; });

  const reasons = Object.entries(d.rejected).sort((a, b) => b[1] - a[1]).map(([r, n]) => `${n} ${r}`).join(", ");
  $("#h-stats").innerHTML = `<div><b>${d.shots}</b> shots in ${Math.round(d.duration / 60)} min</div>
    <div><b>${d.pieces.length}</b> clips found</div>${reasons ? `<div class="faint">left out: ${esc(reasons)}</div>` : ""}
    ${d.people_checked ? "" : `<div class="faint">People were not checked for this movie.</div>`}`;
  drawClipGrid();
  drawExportBox();
}

let clipObserver = null;

/* Motion of the part of the picture a crop shows: the slowest of the squares
   (left / middle / right) that make up most of it. People moving in a part
   that is cropped away don't count. */
function cropMotion(p, crop) {
  const d = S.clips.data;
  if (!p.region_motion) return p.motion;
  const side = d.width > d.height ? d.height / d.width : 1;
  const starts = [0, (1 - side) / 2, 1 - side];
  const width = crop[1] - crop[0];
  const parts = starts.map((s, k) => ({ k, share: Math.max(0, Math.min(crop[1], s + side) - Math.max(crop[0], s)) / Math.min(width, side) }))
    .filter((x) => x.share >= 0.5).map((x) => p.region_motion[x.k]);
  return parts.length ? Math.min(...parts) : Math.max(...p.region_motion);
}

function clipMarkup(i, big = false) {
  const d = S.clips.data, p = d.pieces[i], e = clipEdit(p);
  const [left, right] = e.crop;
  const src = `/media/harvest/preview?movie=${enc(d.movie)}&start=${p.shot_start}&end=${p.shot_end}${big ? "&height=720" : ""}`;
  return `<div class="clip-card ${big ? "big" : ""} ${e.keep ? "" : "rejected"}" data-i="${i}">
      <div class="clip-frame" title="Click to keep or reject · drag the frame or its edges to crop">
        <video muted loop playsinline ${big ? `src="${src}" autoplay` : `preload="none" data-src="${src}"`}></video>
        <div class="shade" style="left:0;width:${left * 100}%"></div>
        <div class="shade" style="left:${right * 100}%;right:0"></div>
        <div class="crop-win" style="left:${left * 100}%;width:${(right - left) * 100}%">
          <i class="handle" data-edge="l"></i><i class="handle" data-edge="r"></i>
          <span class="size">${Math.round((right - left) * d.width)} px</span></div>
        ${(p.people_spans || []).map(([l, r]) => `<i class="person-mark" style="left:${l * 100}%;width:${Math.max(r - l, 0.006) * 100}%" title="A person or animal was found here during this clip"></i>`).join("")}
        <span class="keep-mark">${e.keep ? "✓" : "✕"}</span>
        <span class="time">${fmtTime(e.start)}</span>
        ${big ? "" : `<button class="zoom-btn" title="Enlarge">${ICON.expand}</button>`}
      </div>
      <div class="clip-info">
        <span><b class="dur">${(e.end - e.start).toFixed(2)}s</b> · <span class="mot"></span></span>
        <select class="select mini" data-crop>${cropOptions(e.crop)}</select>
      </div>
      <div class="trim">
        <input type="range" data-edge="start" min="${p.shot_start}" max="${p.shot_end}" step="${TRIM_STEP}" value="${e.start}" title="Start">
        <label class="speed-box" title="Preview speed of this clip (only for watching; it is saved at normal speed)"><input type="number" data-speed min="${SPEED.min}" max="${SPEED.max}" step="${SPEED.step}" value="${e.speed}">×</label>
        <input type="range" data-edge="end" min="${p.shot_start}" max="${p.shot_end}" step="${TRIM_STEP}" value="${e.end}" title="End">
      </div>
    </div>`;
}

/* Everything a clip card does: loop its part of the shot, crop by dragging,
   keep/reject on click, trim. Used by the grid and by the enlarged view. */
function wireClip(card, onChange = () => {}) {
  const c = S.clips, d = c.data, p = d.pieces[+card.dataset.i], e = clipEdit(p), video = $("video", card);
  const offset = (t) => Math.max(0, t - p.shot_start);
  video.addEventListener("loadedmetadata", () => { video.currentTime = offset(e.start); video.playbackRate = e.speed; });
  video.addEventListener("timeupdate", () => {
    if (video.currentTime >= offset(e.end) - 0.05 || video.currentTime < offset(e.start) - 0.3) video.currentTime = offset(e.start);
  });
  const frame = $(".clip-frame", card), win = $(".crop-win", card), select = $("[data-crop]", card);
  const showCrop = () => {
    const [left, right] = e.crop, shades = $$(".shade", card);
    shades[0].style.width = `${left * 100}%`; shades[1].style.left = `${right * 100}%`;
    win.style.left = `${left * 100}%`; win.style.width = `${(right - left) * 100}%`;
    $(".size", win).textContent = `${Math.round((right - left) * d.width)} px`;
    card.classList.toggle("cropped", right - left < 0.999);
    const motion = cropMotion(p, e.crop), still = motion < c.tuning.min_motion;
    const mot = $(".mot", card);
    mot.textContent = `motion ${(motion * 100).toFixed(1)}${still ? " · still" : ""}`;
    mot.classList.toggle("still", still);
    mot.title = p.region_motion ? `Motion left ${(p.region_motion[0] * 100).toFixed(1)} · middle ${(p.region_motion[1] * 100).toFixed(1)} · right ${(p.region_motion[2] * 100).toFixed(1)}` +
      (d.people_checked ? ` · people ${p.people.toFixed(2)}` : "") : "";
  };
  const showKeep = () => {
    card.classList.toggle("rejected", !e.keep);
    $(".keep-mark", card).textContent = e.keep ? "✓" : "✕";
  };
  card.toggleKeep = () => { e.keep = !e.keep; showKeep(); drawCounts(); onChange(); };
  showCrop();
  /* Drag inside the frame to move the crop, drag an edge to resize it (never
     narrower than a TikTok video needs); a click without dragging keeps/rejects. */
  frame.addEventListener("pointerdown", (down) => {
    if (down.button !== 0 || down.target.closest(".zoom-btn")) return;
    const rect = frame.getBoundingClientRect(), from = [...e.crop], m = narrowest();
    const edge = down.target.dataset.edge;
    const at = (down.clientX - rect.left) / rect.width;
    const mode = edge || (at >= from[0] && at <= from[1] && from[1] - from[0] < 0.999 ? "move" : null);
    let dragged = false;
    try { frame.setPointerCapture(down.pointerId); } catch { /* not a real pointer */ }
    const move = (ev) => {
      const dx = (ev.clientX - down.clientX) / rect.width;
      if (!dragged && Math.abs(ev.clientX - down.clientX) < 4) return;
      dragged = true;
      if (!mode) return;
      card.classList.add("dragging");
      let [l, r] = from;
      if (mode === "move") { const w = r - l; l = Math.min(Math.max(l + dx, 0), 1 - w); r = l + w; }
      if (mode === "l") l = Math.min(Math.max(l + dx, 0), r - m);
      if (mode === "r") r = Math.max(Math.min(r + dx, 1), l + m);
      e.crop = [l, r]; showCrop();
    };
    const up = () => {
      frame.removeEventListener("pointermove", move);
      frame.removeEventListener("pointerup", up);
      frame.removeEventListener("pointercancel", up);
      card.classList.remove("dragging");
      if (dragged) { select.innerHTML = cropOptions(e.crop); onChange(); return; }
      card.toggleKeep();
    };
    frame.addEventListener("pointermove", move);
    frame.addEventListener("pointerup", up);
    frame.addEventListener("pointercancel", up);
  });
  const speedBox = $("[data-speed]", card);
  const showDuration = () => {
    const seconds = e.end - e.start, short = seconds < c.tuning.min_length - 0.005;
    const dur = $(".dur", card);
    dur.textContent = `${seconds.toFixed(2)}s`;
    dur.classList.toggle("short", short);
    dur.title = short ? `Trimmed shorter than the shortest clip (${c.tuning.min_length}s)` : "Length of the saved clip";
  };
  showDuration();
  card.setSpeed = (value) => {
    e.speed = clampSpeed(value);
    speedBox.value = e.speed;
    video.playbackRate = e.speed;
    showDuration(); showCrop(); drawCounts();
  };
  // "input" too, so the arrows of the box change the speed right away.
  speedBox.addEventListener("input", () => {
    const value = +speedBox.value;  // don't rewrite the box while typing
    if (speedBox.value !== "" && value >= SPEED.min) { e.speed = clampSpeed(value); video.playbackRate = e.speed; }
  });
  speedBox.addEventListener("change", () => { card.setSpeed(+speedBox.value); onChange(); });
  speedBox.addEventListener("pointerdown", (ev) => ev.stopPropagation());
  select.addEventListener("change", () => {
    const preset = cropPresets().find(([id]) => id === select.value);
    if (preset) { e.crop = [...preset[2]]; showCrop(); onChange(); }
  });
  $$(".trim input[type=range]", card).forEach((input) => input.addEventListener("input", () => {
    let value = +input.value;
    if (input.dataset.edge === "start") { value = Math.min(value, e.end - MIN_CLIP); e.start = value; }
    else { value = Math.max(value, e.start + MIN_CLIP); e.end = value; }
    input.value = value;
    showDuration();
    $(".time", card).textContent = fmtTime(e.start);
    if (video.readyState >= 1) video.currentTime = offset(input.dataset.edge === "start" ? e.start : Math.max(e.start, e.end - 1));
    drawCounts(); onChange();
  }));
  const zoom = $(".zoom-btn", card);
  if (zoom) zoom.addEventListener("click", (ev) => { ev.stopPropagation(); openClip(+card.dataset.i); });
}

function drawClipGrid() {
  const c = S.clips, d = c.data, grid = $("#h-grid");
  if (!grid) return;
  if (clipObserver) clipObserver.disconnect();
  grid.innerHTML = d.pieces.map((p, i) => clipMarkup(i)).join("") ||
    `<div class="empty">Nothing matches these filters. Try less motion or a looser people filter.</div>`;
  clipObserver = new IntersectionObserver((entries) => entries.forEach((entry) => {
    const video = entry.target;
    if (entry.isIntersecting) {
      if (!video.src) { video.src = video.dataset.src; }
      video.play().catch(() => {});
    } else video.pause();
  }), { rootMargin: "150px" });
  $$(".clip-card", grid).forEach((card) => { wireClip(card); clipObserver.observe($("video", card)); });
  drawCounts();
}

/* Redraw one card of the grid (after it was changed in the enlarged view). */
function refreshCard(i) {
  const old = $(`#h-grid .clip-card[data-i="${i}"]`);
  if (!old) return;
  const holder = document.createElement("div");
  holder.innerHTML = clipMarkup(i);
  const card = holder.firstElementChild;
  old.replaceWith(card);
  wireClip(card);
  if (clipObserver) clipObserver.observe($("video", card));
}

/* A big view of one clip, with the same crop / trim / keep controls.
   Keys: ← → previous / next, space keeps or rejects, Esc closes. */
function openClip(i) {
  const d = S.clips.data, modal = $("#modal");
  const changed = new Set();
  const show = (index) => {
    i = (index + d.pieces.length) % d.pieces.length;
    const p = d.pieces[i];
    modal.innerHTML = `
      <div class="overlay">
        <div class="clip-zoom">
          <div class="zoom-head">
            <span><b>Clip ${i + 1}</b> of ${d.pieces.length} · ${fmtTime(p.start)} in the movie</span>
            <span class="keys">← → browse · space keep/reject · Esc close</span>
            <button class="icon-btn" id="z-close" title="Close (Esc)">${ICON.close}</button>
          </div>
          ${clipMarkup(i, true)}
          <div class="zoom-bar">
            <button class="btn" id="z-prev">← Previous</button>
            <button class="btn primary" id="z-keep"></button>
            <button class="btn" id="z-next">Next →</button>
          </div>
        </div>
      </div>`;
    const card = $(".clip-card", modal), keep = $("#z-keep");
    const showKeepButton = () => { keep.textContent = clipEdit(p).keep ? "Reject this clip" : "Keep this clip"; };
    wireClip(card, () => { changed.add(i); showKeepButton(); });
    showKeepButton();
    keep.addEventListener("click", () => card.toggleKeep());
    $("#z-prev").addEventListener("click", () => show(i - 1));
    $("#z-next").addEventListener("click", () => show(i + 1));
    $("#z-close").addEventListener("click", close);
    $(".overlay", modal).addEventListener("click", (ev) => { if (ev.target.classList.contains("overlay")) close(); });
  };
  const onKey = (ev) => {
    if (ev.target.matches("input, select, textarea")) return;
    if (ev.key === "Escape") close();
    else if (ev.key === "ArrowLeft") show(i - 1);
    else if (ev.key === "ArrowRight") show(i + 1);
    else if (ev.key === " ") { ev.preventDefault(); $(".clip-card", modal).toggleKeep(); }
    else return;
  };
  function close() {
    document.removeEventListener("keydown", onKey);
    const v = $("video", modal); if (v) { v.pause(); v.removeAttribute("src"); v.load(); }
    modal.innerHTML = "";
    changed.forEach(refreshCard);
    drawCounts();
  }
  document.addEventListener("keydown", onKey);
  show(i);
}

function keptClips() {
  const c = S.clips;
  return c.data.pieces.map((p) => ({ p, e: clipEdit(p) })).filter(({ e }) => e.keep);
}

function drawCounts() {
  const c = S.clips;
  if (!c.data) return;
  const kept = keptClips(), seconds = kept.reduce((sum, { e }) => sum + e.end - e.start, 0);
  const count = $("#h-count");
  if (count) count.innerHTML = `Keeping <b>${kept.length}</b> of ${c.data.pieces.length} · ${(seconds / 60).toFixed(1)} min · click a clip to keep or reject it`;
  const button = $("#h-save");
  if (button) { button.textContent = `Save ${kept.length} clip${kept.length === 1 ? "" : "s"}`; button.disabled = !kept.length; }
}

function drawExportBox() {
  const c = S.clips, d = c.data, box = $("#h-export");
  if (!box) return;
  const folders = c.state.folders;
  const known = folders.some((f) => f.name === c.folder);
  const already = d.harvested_in.includes(c.folder);
  box.innerHTML = `
    <div class="panel-head"><h3>Save</h3></div>
    <div class="field-label">Clip folder</div>
    <select class="select" id="h-folder">
      ${folders.map((f) => `<option value="${esc(f.name)}" ${f.name === c.folder ? "selected" : ""}>${esc(f.name)} · ${f.clips} clips</option>`).join("")}
      <option value="__new" ${known ? "" : "selected"}>New folder…</option>
    </select>
    <input class="input ${known ? "hidden" : ""}" id="h-newfolder" placeholder="Folder name" value="${known ? "" : esc(c.folder || "")}" style="margin-top:8px">
    <div class="field-label" style="margin-top:12px">File names</div>
    <input class="input" id="h-name" value="${esc(c.name)}">
    <div class="hint">Saved as “${esc(c.name)} (1).mp4”, “${esc(c.name)} (2).mp4”, … after any that exist.</div>
    ${already ? `<div class="callout warn" style="margin-top:10px">${esc(c.folder)} already has clips of this movie. Saving adds them again.</div>` : ""}
    <button class="btn primary big" id="h-save" style="margin-top:14px">Save</button>
    ${c.lastJob && c.lastJob.result ? `<button class="btn small ghost" id="h-show" style="margin-top:8px">${ICON.folder} Open ${esc(c.lastJob.result.folder)}</button>` : ""}`;
  $("#h-folder").addEventListener("change", (e) => {
    if (e.target.value === "__new") { $("#h-newfolder").classList.remove("hidden"); $("#h-newfolder").focus(); c.folder = $("#h-newfolder").value.trim(); }
    else { c.folder = e.target.value; }
    saveClipsPrefs(); drawExportBox();
  });
  $("#h-newfolder").addEventListener("input", (e) => { c.folder = e.target.value.trim(); saveClipsPrefs(); });
  $("#h-name").addEventListener("input", (e) => { c.name = e.target.value.trim(); });
  $("#h-save").addEventListener("click", (e) => attempt(async () => {
    const clips = keptClips().map(({ p, e: edit }) => ({ start: edit.start, end: edit.end, regions: "LCR", crop: edit.crop,
                                                        motion: p.motion, people: p.people, shot: p.shot }));
    const job = await api("/api/harvest/export", { body: { movie: d.movie, folder: c.folder, name: c.name, clips } });
    c.state.job = job; drawHarvestJob(); pollHarvest();
    $("#h-job").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, e.currentTarget));
  const show = $("#h-show");
  if (show) show.addEventListener("click", (e) => attempt(() => api("/api/harvest/show-folder", { body: { folder: c.lastJob.result.folder } }), e.currentTarget));
  drawCounts();
}

/* ------------------------------------------------------------------ settings */

async function renderSettings(view) {
  S.settingsDraft = S.settingsDraft || {};
  view.innerHTML = `<div class="view-head"><div><h1>Settings</h1></div>
    <p>Global settings from settings.yaml. Changes apply to new videos right away; an account that sets its own value keeps it.</p>
    <div class="spacer"></div>
    <button class="btn ghost" id="set-export" title="Save a copy of settings.yaml somewhere">Export…</button>
    <button class="btn ghost" id="set-import" title="Load the settings of an exported file (review, then Save)">Import…</button>
    <button class="btn ghost" id="set-make-defaults" title="Reset (one setting or all) will go back to the values saved now">Make these the defaults</button>
    <button class="btn" id="set-reset-all">${ICON.again} Reset all to defaults</button></div>
    <div class="set-layout">
      <div id="set-body"><div class="empty"><span class="spin" style="display:inline-block"></span></div></div>
      <aside class="panel set-preview" id="set-preview">
        <div class="panel-head"><h3>Text preview</h3><span class="count" id="pv-where"></span></div>
        <div class="pv-frame"><img id="pv-img" alt=""><div class="pv-busy hidden" id="pv-busy"><span class="spin"></span></div></div>
        <div class="pv-search"><div class="search">${ICON.search}<input class="input" id="pv-query"
          placeholder="Verse, e.g. 2:255 · maryam 93 · luhaidan baqarah" value="${esc((S.preview && S.preview.query) || "")}"></div>
          <button class="icon-btn ${S.preview && S.preview.query ? "" : "hidden"}" id="pv-clear" title="Back to the longest lines">${ICON.close}</button></div>
        <div class="pv-controls">
          <button class="btn small" id="pv-prev" title="A longer line">‹</button>
          <span id="pv-rank" class="grow"></span>
          <button class="btn small" id="pv-next" title="A shorter line">›</button>
          <button class="btn small ghost" id="pv-random">Random line</button>
        </div>
        <p class="set-help">One frame for <b>${esc(S.account)}</b> with the settings on this page, saved or not. It starts at the longest line in your library: if that fits, everything fits.</p>
      </aside>
    </div>
    <div class="save-bar hidden" id="set-bar"><span id="set-count"></span><span class="grow"></span>
      <button class="btn ghost" id="set-discard">Discard</button><button class="btn primary" id="set-save">Save settings</button></div>`;
  const sections = await api("/api/settings");
  drawSettings(sections);
  loadClipLengths();
  S.preview = S.preview || { pick: "longest", index: 0, query: "" };
  const searching = () => S.preview.query && S.preview.pick === "search";
  $("#pv-prev").onclick = () => {
    if (!searching()) S.preview.pick = "longest";
    S.preview.index = searching() ? S.preview.index - 1 : Math.max(0, S.preview.index - 1); loadPreview();
  };
  $("#pv-next").onclick = () => { if (!searching()) S.preview.pick = "longest"; S.preview.index += 1; loadPreview(); };
  $("#pv-random").onclick = () => { S.preview.pick = "random"; loadPreview(); };
  const query = $("#pv-query");
  const search = () => {
    S.preview.query = query.value.trim();
    S.preview.pick = S.preview.query ? "search" : "longest"; S.preview.index = 0;
    $("#pv-clear").classList.toggle("hidden", !S.preview.query);
    loadPreview();
  };
  query.addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
  query.addEventListener("change", search);
  $("#pv-clear").onclick = () => { query.value = ""; search(); };
  $("#set-export").onclick = (e) => attempt(async () => {
    const res = await api("/api/settings/export", { body: {} });
    if (res.path) toast(`Settings exported to ${res.path}`, "good");
  }, e.currentTarget);
  $("#set-import").onclick = (e) => attempt(async () => {
    const res = await api("/api/settings/import", { body: {} });
    if (!res.path) return;
    const n = Object.keys(res.changes).length;
    if (res.problems.length) toast(`Skipped: ${res.problems.join(" · ")}`, "bad");
    if (!n) { toast("Those settings are the same as yours: nothing to change"); return; }
    Object.assign(S.settingsDraft, res.changes);
    drawSettings(await api("/api/settings"));
    schedulePreview();
    toast(`${n} setting${n === 1 ? "" : "s"} loaded from ${res.path.split(/[\\/]/).pop()} · review and press Save settings`, "good");
  }, e.currentTarget);
  $("#set-make-defaults").onclick = (e) => {
    if (Object.keys(S.settingsDraft).length) { toast("Save or discard your changes first", "bad"); return; }
    if (!confirm("Make the current settings the defaults? 'Reset to default' will then go back to these values.")) return;
    attempt(async () => {
      const res = await api("/api/settings/make-defaults", { body: {} });
      drawSettings(res.sections);
      toast("The current settings are now the defaults (settings.defaults.yaml)", "good");
    }, e.currentTarget);
  };
  loadPreview();
}

/* The text preview: one frame rendered by the server with the draft settings. */
let previewTimer = null, previewSeq = 0;
function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(loadPreview, 700);
}
async function loadPreview() {
  const img = $("#pv-img");
  if (!img) return;
  const seq = ++previewSeq;
  $("#pv-busy").classList.remove("hidden");
  try {
    const searching = S.preview.pick === "search" && S.preview.query;
    const res = await api("/api/settings/preview", { body: { changes: S.settingsDraft, account: S.account,
                                                              pick: S.preview.pick, index: S.preview.index,
                                                              query: searching ? S.preview.query : "" } });
    if (seq !== previewSeq || !$("#pv-img")) return;
    img.src = res.image;
    $("#pv-where").textContent = res.where;
    if (res.matches != null) S.preview.index = ((S.preview.index % res.matches) + res.matches) % res.matches;
    $("#pv-rank").textContent = res.matches != null ? `${S.preview.index + 1} of ${res.matches} match${res.matches === 1 ? "" : "es"}`
      : S.preview.pick === "random" ? "random line"
      : `${S.preview.index === 0 ? "longest" : `${S.preview.index + 1}. longest`} of ${res.count.toLocaleString()} lines`;
  } catch (error) {
    if (seq === previewSeq && $("#pv-where")) $("#pv-where").textContent = error.message;
  } finally {
    if (seq === previewSeq && $("#pv-busy")) $("#pv-busy").classList.add("hidden");
  }
}

/* Colours are stored as "rgb(r, g, b)" or [r, g, b]; the colour picker wants #rrggbb. */
function colorToHex(value) {
  if (value == null || value === "") return "";
  const parts = Array.isArray(value) ? value : String(value).match(/\d+/g);
  if (String(value).startsWith("#")) return String(value);
  if (!parts || parts.length < 3) return "";
  return "#" + parts.slice(0, 3).map((n) => Math.max(0, Math.min(255, +n)).toString(16).padStart(2, "0")).join("");
}

/* How many clips are usable at the minimum clip length being typed. */
async function loadClipLengths() {
  try { S.clipLengths = await api("/api/clips/lengths"); } catch { return; }
  drawUsable();
  if (S.clipLengths.scanning && S.view === "settings") setTimeout(loadClipLengths, 1200);
}

function drawUsable() {
  const field = $('[data-key="defaults.video.min_clip_duration"]');
  if (!field || !S.clipLengths) return;
  const row = field.closest(".set-row");
  let box = row.nextElementSibling;
  if (!box || !box.classList.contains("set-usable")) {
    box = document.createElement("div");
    box.className = "set-usable";
    row.after(box);
  }
  const number = (key, fallback) => {
    const el = $(`[data-key="${key}"]`);
    const v = el ? parseFloat(el.value) : NaN;
    return Number.isFinite(v) && v > 0 ? v : fallback;
  };
  const minimum = number("defaults.video.min_clip_duration", 0);
  const speed = number("defaults.video.clip_speed", 1);
  const data = S.clipLengths;
  const rows = data.folders.map((f) => {
    const measured = f.lengths.filter((l) => l != null);
    const ok = measured.filter((l) => Math.max(l - 0.1, 0) / speed >= minimum).length;
    const share = f.total ? ok / f.total : 0;
    const missing = f.total - measured.length;
    return `<div class="usable-row ${share < 0.5 ? "low" : ""}">
      <div><b>${esc(f.folder)}</b><small>${f.accounts.map(esc).join(", ")}</small></div>
      <div class="usable-count">${ok}<span> of ${f.total} usable</span>${missing ? `<small>${missing} not measured yet</small>` : ""}</div>
      <div class="usable-bar"><i style="width:${(share * 100).toFixed(1)}%"></i></div>
    </div>`;
  }).join("");
  box.innerHTML = `<div class="usable-head">Clips at least ${minimum.toLocaleString()}s long${speed !== 1 ? ` (at ${speed}× speed)` : ""}
      ${data.scanning ? `<span class="badge"><span class="spin" style="width:11px;height:11px;display:inline-block;vertical-align:-1px"></span>
        measuring clip lengths ${data.done}/${data.total || "…"}</span>` : ""}</div>${rows}`;
}

function drawSettings(sections) {
  const draft = S.settingsDraft;
  const value = (item) => (item.key in draft ? draft[item.key] : item.value);
  const isDefault = (item) => {
    const v = value(item), d = item.default;
    if (v == null || d == null) return v == null && d == null;
    if (item.kind === "color") return colorToHex(v) === colorToHex(d);
    return typeof d === "number" ? Number(v) === d : String(v) === String(d);
  };
  const field = (item) => {
    const v = value(item), id = `set-${item.key.replace(/\./g, "-")}`;
    if (item.kind === "bool") {
      return `<label class="toggle"><input type="checkbox" id="${id}" data-key="${esc(item.key)}" ${v ? "checked" : ""}><span class="track"></span></label>`;
    }
    if (item.kind === "color") {
      const hex = colorToHex(v);
      return `<div class="set-color ${hex ? "" : "empty"}"><input type="color" id="${id}" data-key="${esc(item.key)}" value="${hex || "#ffffff"}">
        <span class="hex">${hex || esc(item.null_label)}</span>
        ${item.nullable && hex ? `<button class="icon-btn" data-clear="${esc(item.key)}" title="Use the ${esc(item.null_label)}">${ICON.close}</button>` : ""}</div>`;
    }
    if (item.kind === "choice") {
      return `<select class="select" id="${id}" data-key="${esc(item.key)}">${item.choices.map((c) =>
        `<option value="${esc(c)}" ${String(c) === String(v) ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
    }
    const number = item.kind === "float" || item.kind === "int";
    return `<div class="set-input"><input class="input" id="${id}" data-key="${esc(item.key)}" ${number ? `type="number" step="any"
      ${item.min != null ? `min="${item.min}"` : ""} ${item.max != null ? `max="${item.max}"` : ""}` : `type="text"`}
      value="${v == null ? "" : esc(v)}" placeholder="${item.nullable ? esc(item.null_label) : ""}">
      ${item.unit ? `<span class="unit">${esc(item.unit)}</span>` : ""}</div>`;
  };
  $("#set-body").innerHTML = `<div class="set-grid">${sections.map((s) => `
    <div class="panel set-card">
      <div class="panel-head"><h3>${esc(s.title)}</h3></div>
      ${s.help ? `<p class="set-help">${esc(s.help)}</p>` : ""}
      ${s.settings.map((item) => `
        <div class="set-row ${item.key in draft ? "changed" : ""}">
          <div class="set-label"><span>${esc(item.label)}</span>
            ${item.help ? `<small>${esc(item.help)}</small>` : ""}
            ${item.overridden_by.length ? `<small class="override">Overridden by: ${item.overridden_by.map(esc).join(", ")}</small>` : ""}</div>
          <div class="set-field">${field(item)}
            ${item.has_default ? `<button class="icon-btn set-reset ${isDefault(item) ? "hidden" : ""}" data-reset="${esc(item.key)}"
              title="Reset to default: ${esc(item.default == null ? item.null_label : item.kind === "color" ? colorToHex(item.default) : item.default)}${item.unit && item.default != null ? " " + esc(item.unit) : ""}">${ICON.again}</button>` : ""}</div>
        </div>`).join("")}
    </div>`).join("")}</div>`;

  const items = Object.fromEntries(sections.flatMap((s) => s.settings).map((i) => [i.key, i]));
  const setDraft = (item, v) => {
    const same = v === item.value || (v != null && item.value != null && String(v) === String(item.value));
    if (same) delete draft[item.key]; else draft[item.key] = v;
    const row = $(`[data-key="${CSS.escape(item.key)}"]`).closest(".set-row");
    row.classList.toggle("changed", !same);
    const reset = $(".set-reset", row);
    if (reset) reset.classList.toggle("hidden", isDefault(item));
  };
  const textKey = (key) => key.startsWith("defaults.text.") || key.startsWith("themes.") || key === "defaults.theme";
  const drawColor = (item) => {
    const el = $(`[data-key="${CSS.escape(item.key)}"]`), box = el.closest(".set-color");
    const hex = item.key in draft ? colorToHex(draft[item.key]) : colorToHex(item.value);
    box.classList.toggle("empty", !hex);
    $(".hex", box).textContent = hex || item.null_label;
  };
  let previewKeys = false;
  const update = () => {
    if (previewKeys) { schedulePreview(); previewKeys = false; }
    drawUsable();
    const n = Object.keys(draft).length;
    $("#set-bar").classList.toggle("hidden", !n);
    $("#set-count").textContent = `${n} unsaved change${n === 1 ? "" : "s"}`;
  };
  $$("#set-body [data-key]").forEach((el) => el.addEventListener(el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input", () => {
    const item = items[el.dataset.key];
    let v = el.type === "checkbox" ? el.checked : el.value;
    if ((item.kind === "float" || item.kind === "int") && v !== "") v = Number(v);
    if (v === "" && item.nullable) v = null;
    if (item.kind === "color" && colorToHex(item.value) === v) v = item.value;  // unchanged
    setDraft(item, v);
    if (item.kind === "color") drawColor(item);
    if (textKey(item.key)) previewKeys = true;
    update();
  }));
  // Reset puts the default in the form; Save writes it (Discard undoes it).
  const showValue = (item) => {
    const el = $(`[data-key="${CSS.escape(item.key)}"]`);
    const v = item.default;
    if (el.type === "checkbox") el.checked = !!v;
    else if (item.kind === "color") el.value = colorToHex(v) || "#ffffff";
    else el.value = v == null ? "" : v;
    setDraft(item, v);
    if (item.kind === "color") drawColor(item);
    if (textKey(item.key)) previewKeys = true;
  };
  $$("#set-body [data-clear]").forEach((b) => b.addEventListener("click", () => {
    const item = items[b.dataset.clear];
    setDraft(item, null); drawColor(item); b.remove(); previewKeys = true; update();
  }));
  $$("#set-body [data-reset]").forEach((b) => b.addEventListener("click", () => { showValue(items[b.dataset.reset]); update(); }));
  $("#set-reset-all").onclick = () => {
    const off = Object.values(items).filter((i) => i.has_default && !isDefault(i));
    if (!off.length) { toast("Every setting is already at its default"); return; }
    off.forEach(showValue);
    update();
    toast(`${off.length} setting${off.length === 1 ? "" : "s"} set back to the default · press Save settings to keep`, "good");
  };
  $("#set-discard").onclick = () => { S.settingsDraft = {}; drawSettings(sections); schedulePreview(); };
  $("#set-save").onclick = (e) => attempt(async () => {
    const res = await api("/api/settings", { body: { changes: draft } });
    S.settingsDraft = {};
    toast(res.changed.length ? `Saved ${res.changed.length} setting${res.changed.length === 1 ? "" : "s"} · old file kept as settings.yaml.bak`
                             : "Nothing changed", "good");
    drawSettings(res.sections);
  }, e.currentTarget);
  update();
}

/* ------------------------------------------------------------------ clip folders */

S.folders = { id: store.get("clipFolder", null), filter: "all", data: null, list: null };

async function renderFolders(view) {
  const f = S.folders;
  view.innerHTML = `
    <div class="view-head">
      <div><h1>Clip folders</h1></div>
      <p>Every background clip, folder by folder. Click a clip to disable it: it stays in the folder but is never used as footage. Click it again to use it again.</p>
    </div>
    <div class="cf-layout">
      <div class="panel cf-list"><div class="panel-head"><h3>Folders</h3><span class="count" id="cf-count"></span></div><div class="list" id="cf-folders"></div></div>
      <div class="panel cf-main" id="cf-main"><div class="empty"><span class="spin" style="display:inline-block"></span></div></div>
    </div>`;
  f.list = await api("/api/clip-folders");
  if (!f.list.some((x) => x.id === f.id)) f.id = (f.list.find((x) => x.accounts.length) || f.list[0] || {}).id || null;
  drawFolderList();
  loadFolder();
}

function drawFolderList() {
  const f = S.folders;
  $("#cf-count").textContent = f.list.length;
  $("#cf-folders").innerHTML = f.list.map((x) => `
    <button class="item ${x.id === f.id ? "active" : ""}" data-id="${esc(x.id)}">
      <span class="main-text"><span class="title">${esc(x.name)}</span>
        <span class="meta">${x.total} clip${x.total === 1 ? "" : "s"}${x.disabled ? ` · <b class="cf-off">${x.disabled} disabled</b>` : ""}${x.accounts.length ? ` · ${x.accounts.map(esc).join(", ")}` : " · no account uses it"}</span></span>
    </button>`).join("") || `<div class="empty">No clip folders yet.</div>`;
  $$("#cf-folders .item").forEach((b) => b.addEventListener("click", () => {
    S.folders.id = b.dataset.id; store.set("clipFolder", b.dataset.id); drawFolderList(); loadFolder();
  }));
}

async function loadFolder() {
  const f = S.folders;
  if (!f.id) { $("#cf-main").innerHTML = `<div class="empty">No clip folder selected.</div>`; return; }
  f.data = null;
  $("#cf-main").innerHTML = `<div class="empty"><span class="spin" style="display:inline-block"></span></div>`;
  const data = await api(`/api/clip-folder?f=${enc(f.id)}`);
  if (data.id !== f.id) return;
  f.data = data;
  drawFolder();
}

function drawFolder() {
  const f = S.folders, d = f.data, main = $("#cf-main");
  const off = d.clips.filter((c) => c.disabled).length;
  const shown = d.clips.map((c, i) => ({ c, i })).filter(({ c }) => f.filter === "all" || (f.filter === "off") === c.disabled);
  main.innerHTML = `
    <div class="panel-head"><h3>${esc(d.name)}</h3>
      <span class="count">${d.clips.length - off} in use${off ? ` · ${off} disabled` : ""}</span></div>
    <div class="toolbar cf-toolbar">
      <div class="seg">${[["all", "All"], ["on", "In use"], ["off", "Disabled"]].map(([k, l]) =>
        `<button class="${f.filter === k ? "active" : ""}" data-filter="${k}">${l}</button>`).join("")}</div>
      <span class="grow"></span>
      <button class="btn small ghost" id="cf-open">${ICON.folder} Open folder</button>
    </div>
    <div class="cf-grid" id="cf-grid">${shown.map(({ c, i }) => `
      <div class="cf-card ${c.disabled ? "off" : ""}" data-i="${i}">
        <div class="cf-frame"><img loading="lazy" decoding="async" alt="" src="${clipUrl(d, c, true)}">
          <span class="cf-badge">Disabled</span>
          <button class="cf-zoom" data-zoom title="Watch full size">${ICON.expand}</button></div>
        <div class="cf-info"><span class="cf-name">${esc(c.name)}</span><span>${c.duration ? `${c.duration.toFixed(1)}s` : ""}</span></div>
      </div>`).join("") || `<div class="empty">${f.filter === "off" ? "No disabled clips in this folder." : "No clips here."}</div>`}</div>
    <div class="cf-hint">Click a clip to disable it (or use it again) · hover to play · ${ICON.expand} or double-click for full size</div>`;
  $$("[data-filter]", main).forEach((b) => b.addEventListener("click", () => { f.filter = b.dataset.filter; drawFolder(); }));
  $("#cf-open").addEventListener("click", (e) => attempt(() => api("/api/clip-folder/open", { body: { f: d.id } }), e.currentTarget));
  // Stills in the grid; one video at a time, only on the card under the mouse
  // (hundreds of <video>s make the browser drop and reload them while scrolling).
  $$(".cf-card", main).forEach((card) => {
    const i = +card.dataset.i, clip = d.clips[i];
    let timer = null;
    card.addEventListener("mouseenter", () => { timer = setTimeout(() => hoverPlay(card, clipUrl(d, clip)), 220); });
    card.addEventListener("mouseleave", () => { clearTimeout(timer); hoverStop(card); });
    card.addEventListener("click", (e) => {
      if (e.target.closest("[data-zoom]")) { openFolderClip(i); return; }
      if (e.detail > 1) return;  // part of a double-click
      clearTimeout(card.clickTimer);
      card.clickTimer = setTimeout(() => toggleClip(i), 230);
    });
    card.addEventListener("dblclick", () => { clearTimeout(card.clickTimer); openFolderClip(i); });
  });
}

function clipUrl(d, clip, thumb = false) {
  return `/media/${thumb ? "clip-thumb" : "clip"}?f=${enc(d.id)}&name=${enc(clip.name)}`;
}

function hoverPlay(card, src) {
  hoverStop(document);
  const video = document.createElement("video");
  Object.assign(video, { muted: true, loop: true, playsInline: true, autoplay: true, src });
  video.className = "cf-hover";
  video.addEventListener("playing", () => video.classList.add("on"));
  $(".cf-frame", card).appendChild(video);
}

function hoverStop(root) {
  $$(".cf-hover", root).forEach((v) => { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); });
}

/* Disable a clip or use it again, and update every place that shows it. */
async function toggleClip(i) {
  const f = S.folders, d = f.data, clip = d.clips[i];
  return attempt(async () => {
    const res = await api("/api/clip-folder/disable", { body: { f: d.id, names: [clip.name], disabled: !clip.disabled } });
    d.clips.forEach((c) => { c.disabled = res.clips.find((r) => r.name === c.name).disabled; });
    const n = d.clips.filter((c) => c.disabled).length;
    const card = $(`#cf-grid .cf-card[data-i="${i}"]`);
    if (card) card.classList.toggle("off", clip.disabled);
    if (f.filter !== "all" && !$("#modal .cf-zoombox")) drawFolder();
    const count = $("#cf-main .panel-head .count");
    if (count) count.textContent = `${d.clips.length - n} in use${n ? ` · ${n} disabled` : ""}`;
    const item = f.list.find((x) => x.id === d.id); if (item) { item.disabled = n; drawFolderList(); }
    toast(`${clip.name} ${clip.disabled ? "disabled" : "back in use"}`, "good");
  });
}

/* A clip full size, with browsing and the same disable switch. */
function openFolderClip(i) {
  const f = S.folders, d = f.data, modal = $("#modal");
  hoverStop(document);
  const order = d.clips.map((c, n) => n).filter((n) => f.filter === "all" || (f.filter === "off") === d.clips[n].disabled);
  let pos = Math.max(order.indexOf(i), 0);
  const show = () => {
    const clip = d.clips[order[pos]];
    modal.innerHTML = `
      <div class="overlay">
        <div class="cf-zoombox ${clip.disabled ? "off" : ""}">
          <div class="zoom-head">
            <span><b>${esc(clip.name)}</b> · ${pos + 1} of ${order.length}${clip.duration ? ` · ${clip.duration.toFixed(1)}s` : ""}</span>
            <span class="keys">← → browse · D disable · Esc close</span>
            <button class="icon-btn" id="z-close" title="Close (Esc)">${ICON.close}</button>
          </div>
          <div class="cf-zoomframe"><video controls autoplay loop muted playsinline src="${clipUrl(d, clip)}"></video>
            <span class="cf-badge">Disabled</span></div>
          <div class="zoom-bar">
            <button class="btn" id="z-prev">← Previous</button>
            <button class="btn ${clip.disabled ? "primary" : ""}" id="z-toggle">${clip.disabled ? "Use this clip again" : "Disable this clip"}</button>
            <button class="btn" id="z-next">Next →</button>
          </div>
        </div>
      </div>`;
    $("#z-prev").addEventListener("click", () => go(-1));
    $("#z-next").addEventListener("click", () => go(1));
    $("#z-toggle").addEventListener("click", toggle);
    $("#z-close").addEventListener("click", close);
    $(".overlay", modal).addEventListener("click", (ev) => { if (ev.target.classList.contains("overlay")) close(); });
  };
  const stopVideo = () => { const v = $("video", modal); if (v) { v.pause(); v.removeAttribute("src"); v.load(); } };
  const go = (step) => { stopVideo(); pos = (pos + step + order.length) % order.length; show(); };
  const toggle = async () => {
    await toggleClip(order[pos]);
    const clip = d.clips[order[pos]], box = $(".cf-zoombox", modal), button = $("#z-toggle");
    box.classList.toggle("off", clip.disabled);
    button.textContent = clip.disabled ? "Use this clip again" : "Disable this clip";
    button.classList.toggle("primary", clip.disabled);
  };
  const onKey = (ev) => {
    if (ev.target instanceof Element && ev.target.matches("input, select, textarea")) return;
    if (ev.key === "Escape") close();
    else if (ev.key === "ArrowLeft") go(-1);
    else if (ev.key === "ArrowRight") go(1);
    else if (ev.key === "d" || ev.key === "D") toggle();
    else return;
    ev.preventDefault();
  };
  function close() {
    document.removeEventListener("keydown", onKey);
    stopVideo();
    modal.innerHTML = "";
    if (f.filter !== "all") drawFolder();
    const card = $(`#cf-grid .cf-card[data-i="${order[pos]}"]`);
    if (card) card.scrollIntoView({ block: "nearest" });
  }
  document.addEventListener("keydown", onKey);
  show();
}

/* ------------------------------------------------------------------ go */

boot().catch((error) => {
  $("#view").innerHTML = `<div class="callout bad">Could not start: ${esc(error.message)}</div>`;
});
