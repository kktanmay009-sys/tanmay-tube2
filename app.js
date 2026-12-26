// ==========================================================================
// Tanmay Tube v2 — page logic
// --------------------------------------------------------------------------
// Flow: paste link -> POST /api/info -> quality cards -> tap Download ->
// POST /api/download -> file streams back with a live progress bar and a
// real MB/s speed meter, then the browser saves it.
//
// The backend address comes from config.js (window.TANMAY_TUBE_API).
// Empty means "same site" (page served by the Render backend itself).
// ==========================================================================

"use strict";

const API_BASE = (window.TANMAY_TUBE_API || "").replace(/\/+$/, "");
const $ = (id) => document.getElementById(id);

const urlEl = $("url");
const goBtn = $("go");
const errEl = $("error");
const resEl = $("result");
const hintEl = $("hint");
const statusEl = $("engineStatus");

let currentUrl = "";
let busy = false;

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function fmtDuration(seconds) {
  if (!seconds) return "";
  seconds = Math.round(seconds);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0");
}

function showError(message, detail) {
  if (!message) { errEl.style.display = "none"; errEl.innerHTML = ""; return; }
  errEl.innerHTML = esc(message) +
    (detail ? `<span class="detail">${esc(detail)}</span>` : "");
  errEl.style.display = "block";
}

async function apiPost(path, body) {
  let response;
  try {
    response = await fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (networkError) {
    throw new Error(
      "Could not reach the download engine. If it was sleeping (free server), " +
      "wait 50 seconds and tap Fetch again."
    );
  }
  return response;
}

// ---------------------------------------------------------------------------
// Engine status dot — checks /health so the user knows the backend is awake
// ---------------------------------------------------------------------------

async function checkEngine() {
  try {
    const r = await fetch(API_BASE + "/health");
    const data = await r.json();
    if (data.ok) {
      const pot = data.pot_provider && data.pot_provider.up;
      statusEl.className = "engine-status ready";
      statusEl.innerHTML = `<span class="dot"></span>Engine ready` +
        (pot ? " · PO-token active" : "") +
        (data.cookies_present ? " · cookies loaded" : "");
      return;
    }
    throw new Error("not ok");
  } catch {
    statusEl.className = "engine-status down";
    statusEl.innerHTML = `<span class="dot"></span>Engine waking up or unreachable — ` +
      `first Fetch can take about a minute on the free server.`;
  }
}
checkEngine();

// ---------------------------------------------------------------------------
// Link box: platform auto-detect + paste button + Enter key
// ---------------------------------------------------------------------------

urlEl.addEventListener("input", () => {
  const value = urlEl.value.toLowerCase();
  if (value.includes("youtube") || value.includes("youtu.be")) {
    hintEl.innerHTML = `<span class="platform yt">● YouTube link detected</span> — tap Fetch to see all qualities.`;
  } else if (value.includes("instagram")) {
    hintEl.innerHTML = `<span class="platform ig">● Instagram link detected</span> — tap Fetch to see all qualities.`;
  } else {
    hintEl.textContent = "Works with youtube.com, youtu.be, Shorts, instagram.com posts, reels & carousels.";
  }
});

urlEl.addEventListener("keydown", (event) => {
  if (event.key === "Enter") fetchInfo();
});

goBtn.addEventListener("click", fetchInfo);

$("paste").addEventListener("click", async () => {
  try {
    urlEl.value = await navigator.clipboard.readText();
    urlEl.dispatchEvent(new Event("input"));
    fetchInfo();
  } catch {
    urlEl.focus();
    showError("Clipboard is blocked by the browser — long-press the box and tap Paste.");
  }
});

// ---------------------------------------------------------------------------
// Fetch: ask the engine for every available quality
// ---------------------------------------------------------------------------

async function fetchInfo() {
  const url = urlEl.value.trim();
  if (!url) { showError("Paste a link first."); urlEl.focus(); return; }

  showError("");
  resEl.style.display = "none";
  goBtn.disabled = true;
  goBtn.textContent = "Fetching…";
  hintEl.textContent = "Asking the engine… first time after sleep can take about a minute.";

  try {
    const response = await apiPost("/api/info", { url });
    const data = await response.json().catch(() => null);
    if (!data) {
      throw new Error(
        "Download engine not connected yet. Deploy the backend and put its " +
        "link in config.js — see README."
      );
    }
    if (!response.ok) {
      const error = new Error(data.error || "Something went wrong.");
      error.detail = data.detail;
      throw error;
    }
    currentUrl = url;
    render(data);
    checkEngine();
  } catch (error) {
    showError(error.message, error.detail);
  } finally {
    goBtn.disabled = false;
    goBtn.textContent = "Fetch";
    urlEl.dispatchEvent(new Event("input"));
  }
}

// ---------------------------------------------------------------------------
// Render: thumbnail card + quality grids (video / photo / audio / MP3)
// ---------------------------------------------------------------------------

function qualityCard(item, kind) {
  const best = item.height >= 1080 ? `<span class="pill">BEST</span>` : "";
  const sub = [
    item.quality || "",
    (item.ext || "").toUpperCase(),
    item.filesize_text || "size varies",
    kind === "video" ? (item.needs_merge ? "video + audio merged" : "with audio") : "",
  ].filter(Boolean).join(" · ");
  return `<div class="q">
    <div class="res">${esc(item.label)}${best}</div>
    <div class="sub">${esc(sub)}</div>
    <button onclick="downloadFile(this,'${esc(item.format_id)}','${kind}',${!!item.needs_merge},'${esc(item.ext)}')">⬇ Download</button>
  </div>`;
}

function render(data) {
  let html = `<div class="media">
    ${data.thumbnail ? `<img src="${esc(data.thumbnail)}" alt="">` : ""}
    <div>
      <h2>${esc(data.title)}</h2>
      <p class="meta">
        ${data.uploader ? "By " + esc(data.uploader) + "<br>" : ""}
        ${data.duration ? "Duration " + fmtDuration(data.duration) + " · " : ""}
        ${data.platform === "youtube" ? "YouTube" : "Instagram"}
        ${data.items.length > 1 ? " · " + data.items.length + " items (carousel)" : ""}
      </p>
    </div>
  </div>`;

  data.items.forEach((item, index) => {
    if (data.items.length > 1) {
      html += `<h3>Item ${index + 1}${item.title && item.title !== data.title ? " — " + esc(item.title) : ""}</h3>`;
    }
    if (item.videos.length) {
      html += `<h3>🎬 Video — all qualities</h3>
               <div class="grid">${item.videos.map((v) => qualityCard(v, "video")).join("")}</div>`;
    }
    if (item.images.length) {
      html += `<h3>🖼 Photo</h3>
               <div class="grid">${item.images.map((v) => qualityCard(v, "image")).join("")}</div>`;
    }
    if (item.audios.length || item.videos.length) {
      html += `<h3>🎵 Audio only</h3>
        <div class="grid">
          <div class="q">
            <div class="res">MP3</div>
            <div class="sub">192 kbps · works everywhere</div>
            <button onclick="downloadFile(this,'bestaudio','mp3',false,'mp3')">⬇ Download MP3</button>
          </div>
          ${item.audios.map((a) => qualityCard(a, "audio")).join("")}
        </div>`;
    }
  });

  resEl.innerHTML = html;
  resEl.style.display = "block";
  resEl.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------------------------------------------------------------------------
// Download: stream the file back with progress + speed, then save it
// ---------------------------------------------------------------------------

async function downloadFile(button, formatId, kind, needsMerge, ext) {
  if (busy) return;
  busy = true;

  const box = $("progress");
  const fill = $("barFill");
  const text = $("progressText");
  box.style.display = "block";
  fill.style.width = "4%";
  text.textContent = "Server is fetching the file at full speed… " +
    "(1080p+ takes a little longer because video and audio are merged)";
  showError("");

  button.disabled = true;
  const oldLabel = button.textContent;
  button.textContent = "Downloading…";
  const startedAt = performance.now();

  try {
    const response = await apiPost("/api/download", {
      url: currentUrl,
      format_id: formatId,
      kind: kind,
      needs_merge: needsMerge,
      ext: ext,
    });

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      const error = new Error(data.error || "Download failed. Try another quality.");
      error.detail = data.detail;
      throw error;
    }

    const total = Number(response.headers.get("Content-Length")) || 0;
    const disposition = response.headers.get("Content-Disposition") || "";
    const nameMatch = disposition.match(/filename\*?=(?:UTF-8'')?"?([^";]+)/i);

    const reader = response.body.getReader();
    const chunks = [];
    let received = 0;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      received += value.length;
      const seconds = Math.max((performance.now() - startedAt) / 1000, 0.1);
      const speed = received / 1048576 / seconds;
      if (total) {
        fill.style.width = Math.min(100, (received / total) * 100) + "%";
        text.textContent =
          `Downloading… ${(received / 1048576).toFixed(1)} / ${(total / 1048576).toFixed(1)} MB · ${speed.toFixed(1)} MB/s`;
      } else {
        text.textContent =
          `Downloading… ${(received / 1048576).toFixed(1)} MB · ${speed.toFixed(1)} MB/s`;
      }
    }

    const blob = new Blob(chunks);
    const anchor = document.createElement("a");
    anchor.href = URL.createObjectURL(blob);
    anchor.download = nameMatch ? decodeURIComponent(nameMatch[1]) : "tanmay-tube." + ext;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(anchor.href), 4000);

    fill.style.width = "100%";
    text.textContent = `✅ Done — ${(received / 1048576).toFixed(1)} MB saved. Check your Downloads folder.`;
  } catch (error) {
    showError(error.message, error.detail);
    box.style.display = "none";
  } finally {
    busy = false;
    button.disabled = false;
    button.textContent = oldLabel;
  }
}

// Buttons inside quality cards call this by name.
window.downloadFile = downloadFile;
