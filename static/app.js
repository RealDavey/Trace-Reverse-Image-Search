"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);

let lastQueryBlob = null;   // Blob/File of last query for "add to library"
let lastQueryUrl = null;    // URL form if searched by URL

// ---------- toast ----------
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._t);
  t._t = setTimeout(() => t.classList.remove("show"), 2600);
}

// ---------- icons ----------
const ICONS = {
  x: '<line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line>',
  globe: '<circle cx="12" cy="12" r="10"></circle><line x1="2" y1="12" x2="22" y2="12"></line><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path>',
};
function svg(name, cls = "ic") {
  return `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
}

// Friendly line-illustrations for empty states
const ILLUS = {
  library: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="14" height="14" rx="2"></rect><path d="M7 8h6M7 11h6"></path><path d="M14 14l4-4 3 3v5a2 2 0 0 1-2 2h-3"></path></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="10.5" cy="10.5" r="6.5"></circle><line x1="20" y1="20" x2="15" y2="15"></line><line x1="8" y1="10.5" x2="13" y2="10.5" stroke-dasharray="2 2"></line></svg>',
  dupes: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"></path><path d="M9 11.5l2 2 4-4"></path></svg>',
};

// ---------- friendly empty state ----------
function emptyState(illustration, title, sub) {
  return `<div class="empty"><div class="e-icon">${illustration}</div>
    <h3>${title}</h3><p>${sub}</p></div>`;
}

// ---------- tabs ----------
function showView(name) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
  $$(".view").forEach((v) => v.classList.remove("active"));
  $("#view-" + name).classList.add("active");
  if (name === "library") loadLibrary();
  if (name === "dupes") {} // scan on demand
}
$$(".tab").forEach((tab) => {
  tab.addEventListener("click", () => showView(tab.dataset.view));
});

// ---------- brand (Trace name) -> home ----------
$("#brandHome").addEventListener("click", (e) => {
  e.preventDefault();
  showView("search");
  window.scrollTo({ top: 0, behavior: "smooth" });
});

// ---------- helpers ----------
function scoreColor(score) {
  if (score >= 98) return "var(--good)";
  if (score >= 90) return "var(--warn)";
  if (score >= 65) return "var(--bad)";
  return "var(--line)";
}
function labelClass(label) {
  if (label.startsWith("Exact")) return "dup";
  if (label.startsWith("Very") || label.startsWith("Similar")) return "sim";
  if (label.startsWith("Weak")) return "weak";
  return "none";
}
function fmtBytes(b) {
  if (!b) return "";
  if (b < 1024) return b + " B";
  if (b < 1048576) return (b / 1024).toFixed(1) + " KB";
  return (b / 1048576).toFixed(1) + " MB";
}

function exifLine(m) {
  const e = m.exif || {};
  const parts = [];
  const cam = [e.CameraMake, e.CameraModel].filter(Boolean).join(" ");
  if (cam) parts.push(cam);
  if (e.DateTimeOriginal) parts.push(e.DateTimeOriginal);
  if (e.LensModel) parts.push(e.LensModel);
  if (e.GPS) parts.push(e.GPS);
  return parts.join(" · ");
}

// ---------- SEARCH ----------
const dropzone = $("#dropzone");
const fileInput = $("#fileInput");

dropzone.addEventListener("click", (e) => {
  if (e.target.closest(".url-row")) return;
  fileInput.click();
});
$("#urlInput").addEventListener("click", (e) => e.stopPropagation());
fileInput.addEventListener("change", () => {
  if (fileInput.files[0]) runSearch(fileInput.files[0]);
});
dropzone.addEventListener("dragover", (e) => {
  e.preventDefault(); dropzone.classList.add("drag");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault(); e.stopPropagation(); dropzone.classList.remove("drag");
  const f = e.dataTransfer.files[0];
  if (f) runSearch(f);
});

// Never let a stray file-drop navigate the page away (classic "it redirected me" bug).
// Drops outside the dropzone still search the image — friendly fallback.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.target.closest && e.target.closest("#dropzone")) return; // dropzone handles its own
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (f) {
    showView("search");
    runSearch(f);
    toast("Searching the image you dropped…");
  }
});

// Enter keys: URL search + folder indexing (no <form>, so wire it manually)
$("#urlInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); $("#urlBtn").click(); }
});
$("#folderInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); $("#folderBtn").click(); }
});

$("#urlBtn").addEventListener("click", () => {
  const u = $("#urlInput").value.trim();
  if (!u) return toast("Enter an image URL");
  searchByUrl(u);
});

async function runSearch(file, sourceUrl = null) {
  lastQueryUrl = sourceUrl;
  lastQueryBlob = file;
  const fd = new FormData();
  fd.append("image", file);
  $("#results").classList.remove("hidden");
  document.body.classList.add("has-results");
  $("#matchCount").textContent = "";
  $("#matchGrid").innerHTML =
    Array(6).fill('<div class="shimmer"></div>').join("");
  try {
    const r = await fetch("/api/search", { method: "POST", body: fd });
    const data = await r.json();
    if (data.error) throw new Error(data.error);
    renderSearch(data);
    $("#results").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    toast(e.message || "Search failed");
    $("#matchGrid").innerHTML = emptyState(ILLUS.search, "Search didn't finish",
      "Check the image and your connection, then try again.");
  }
}

async function searchByUrl(url) {
  if (!/^https?:\/\//i.test(url)) url = "https://" + url;
  const btn = $("#urlBtn");
  const orig = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = "Fetching…";
  try {
    // Server-side fetch avoids browser CORS blocks on image hosts
    const resp = await fetch("/api/fetch-image?url=" + encodeURIComponent(url));
    if (!resp.ok) {
      let msg = "Could not fetch that URL";
      try { const j = await resp.json(); if (j.error) msg = j.error; } catch (_) {}
      throw new Error(msg);
    }
    const blob = await resp.blob();
    if (!blob.size) throw new Error("That URL returned nothing");
    const file = new File([blob], "remote.jpg", { type: blob.type || "image/jpeg" });
    await runSearch(file, url);
  } catch (e) {
    toast(e.message || "Could not fetch that URL");
  } finally {
    btn.disabled = false;
    btn.innerHTML = orig;
  }
}

function renderSearch(data) {
  $("#queryImg").src = data.query;
  $("#queryMeta").textContent =
    data.query_dims + " · " + data.library_size + " images in library";
  const strong = data.strong_count || 0;
  $("#matchCount").textContent =
    strong > 0 ? strong + " strong match" + (strong > 1 ? "es" : "") : "no strong matches";

  const grid = $("#matchGrid");
  if (!data.matches.length) {
    if (data.library_size === 0) {
      grid.innerHTML = emptyState(ILLUS.library, "Your library is empty",
        "Add a few images in the Library tab, then come back to find matches here.");
    } else {
      grid.innerHTML = emptyState(ILLUS.search, "No matches found",
        "Nothing in your library looks similar to this image yet.");
    }
  } else {
    grid.innerHTML = data.matches.map(cardHtml).join("");
    bindDelete(grid);
  }
}

function cardHtml(m) {
  const lc = labelClass(m.label);
  const ex = exifLine(m);
  return `
  <div class="card" data-id="${m.id}">
    <span class="label ${lc}">${m.label}</span>
    <button class="del" data-del="${m.id}" title="Remove">${svg("x")}</button>
    <a href="${m.file}" target="_blank" rel="noopener"><img src="${m.thumb}" loading="lazy" alt=""></a>
    <div class="info">
      <div class="fname" title="${m.filename}">${m.filename}</div>
      <div class="meta">${m.width}×${m.height} · ${fmtBytes(m.size_bytes)}</div>
      ${ex ? `<div class="meta">${ex}</div>` : ""}
      <div class="score-bar"><div class="score-fill" style="width:${m.score}%;background:${scoreColor(m.score)}"></div></div>
      <div class="meta" title="aHash ${m.scores.ahash} · dHash ${m.scores.dhash} · pHash ${m.scores.phash}">match ${m.score}% · structure ${m.scores.structure} · color ${m.scores.color}${m.scores.local != null ? " · local " + m.scores.local : ""}</div>
    </div>
  </div>`;
}

function bindDelete(scope) {
  scope.querySelectorAll("[data-del]").forEach((b) => {
    b.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = b.dataset.del;
      await fetch("/api/item/" + id, { method: "DELETE" });
      b.closest(".card").remove();
      toast("Removed");
    });
  });
}

// ---------- Add to library / deep web ----------
$("#addToLib").addEventListener("click", async () => {
  if (!lastQueryBlob) return;
  const fd = new FormData();
  fd.append("image", lastQueryBlob);
  const r = await fetch("/api/index", { method: "POST", body: fd });
  const data = await r.json();
  if (data.error) return toast(data.error);
  toast("Added to library (" + data.library_size + " total)");
});

$("#deepWeb").addEventListener("click", async () => {
  const box = $("#webEngines");
  if (!box.classList.contains("hidden")) { box.classList.add("hidden"); return; }
  const res = await fetch("/api/engines");
  const engines = await res.json();
  const img = $("#queryImg");
  const hosted = img && img.src ? img.src : null;
  const hn = (window.location.hostname || "").toLowerCase();
  const isLocal = hn === "localhost" || hn === "0.0.0.0" || hn === "[::1]" ||
    hn === "::1" || /^127\./.test(hn) || /^192\.168\./.test(hn) ||
    /^10\./.test(hn) || /^172\.(1[6-9]|2\d|3[01])\./.test(hn);
  // Prefer the user's original URL; else the hosted query image when publicly reachable
  const q = lastQueryUrl || (!isLocal ? hosted : null);
  box.innerHTML = engines.map((e) => `
    <a class="engine" data-name="${e.name}" data-upload="${e.upload}" data-search="${e.search || ""}" target="_blank" rel="noopener">
      <span class="engine-icon">${svg("globe")}</span><span>${e.name}</span>
    </a>`).join("");
  box.classList.remove("hidden");
  box.querySelectorAll(".engine").forEach((a) => {
    a.addEventListener("click", (ev) => {
      ev.preventDefault();
      const canUrl = q && a.dataset.search;
      const target = canUrl ? (a.dataset.search + encodeURIComponent(q)) : a.dataset.upload;
      window.open(target, "_blank", "noopener");
      if (canUrl) toast("Opening " + a.dataset.name + " with your image in a new tab");
      else if (isLocal) toast(a.dataset.name + " can't reach localhost — drop your image in manually");
      else toast("Opening " + a.dataset.name + " upload page in a new tab");
    });
  });
  box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  toast("Pick an engine — each opens in a new tab");
});

// ---------- LIBRARY ----------
$("#addBtn").addEventListener("click", () => $("#libFile").click());
$("#libFile").addEventListener("change", async () => {
  const files = $("#libFile").files;
  if (!files.length) return;
  let n = 0;
  for (const f of files) {
    const fd = new FormData();
    fd.append("image", f);
    const r = await fetch("/api/index", { method: "POST", body: fd });
    const d = await r.json();
    if (!d.error) n++;
  }
  toast("Indexed " + n + " image(s)");
  loadLibrary();
});

$("#clearBtn").addEventListener("click", async () => {
  if (!confirm("Remove all indexed images?")) return;
  await fetch("/api/clear", { method: "POST" });
  loadLibrary();
  toast("Library cleared");
});

async function loadLibrary() {
  const grid = $("#libGrid");
  grid.innerHTML = '<div class="empty">Loading…</div>';
  const res = await fetch("/api/items");
  const data = await res.json();
  $("#libMeta").textContent = data.library_size + " image(s) indexed";
  if (!data.items.length) {
    grid.innerHTML = emptyState(ILLUS.library, "Your library is empty",
      "Add images with “Add images”, or index a whole folder using the field above.");
    return;
  }
  grid.innerHTML = data.items.map((m) => {
    const ex = exifLine(m);
    return `
    <div class="card" data-id="${m.id}">
      <button class="del" data-del="${m.id}" title="Remove">${svg("x")}</button>
      <a href="${m.file}" target="_blank" rel="noopener"><img src="${m.thumb}" loading="lazy" alt=""></a>
      <div class="info">
        <div class="fname" title="${m.filename}">${m.filename}</div>
        <div class="meta">${m.width}×${m.height} · ${fmtBytes(m.size_bytes)}</div>
        ${ex ? `<div class="meta">${ex}</div>` : ""}
      </div>
    </div>`;
  }).join("");
  bindDelete(grid);
}

// ---------- Folder indexing ----------
const folderOrig = $("#folderBtn").innerHTML;
$("#folderBtn").addEventListener("click", async () => {
  const path = $("#folderInput").value.trim();
  if (!path) return toast("Enter a server-side folder path");
  $("#folderBtn").innerHTML = "Indexing…";
  $("#folderBtn").classList.add("loading");
  try {
    const r = await fetch("/api/index-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    const d = await r.json();
    if (d.error) toast(d.error);
    else toast(`Indexed ${d.added} image(s) (${d.errors} errors)`);
    loadLibrary();
  } catch (e) {
    toast("Folder index failed");
  } finally {
    $("#folderBtn").innerHTML = folderOrig;
    $("#folderBtn").classList.remove("loading");
  }
});

// ---------- DUPLICATES ----------
$("#scanBtn").addEventListener("click", async () => {
  const res = await fetch("/api/duplicates");
  const data = await res.json();
  const out = $("#dupeResult");
  if (!data.cluster_count) {
    out.innerHTML = emptyState(ILLUS.dupes, "No duplicates found",
      "Nice — your library has no exact or near-duplicate images.");
    return;
  }
  const items = await (await fetch("/api/items")).json();
  const map = {};
  items.items.forEach((i) => (map[i.id] = i));
  let html = `<p class="muted">${data.cluster_count} duplicate cluster(s) among ${data.total} images.</p>`;
  data.groups.forEach((grp, idx) => {
    html += `<div class="dupe-group"><h3>Cluster ${idx + 1} — ${grp.length} images</h3><div class="grid">`;
    grp.forEach((id) => {
      const m = map[id];
      if (!m) return;
      html += `<div class="card" data-id="${m.id}">
        <button class="del" data-del="${m.id}" title="Remove">${svg("x")}</button>
        <a href="${m.file}" target="_blank" rel="noopener"><img src="${m.thumb}" loading="lazy" alt=""></a>
        <div class="info"><div class="fname" title="${m.filename}">${m.filename}</div>
        <div class="meta">${m.width}×${m.height}</div></div></div>`;
    });
    html += `</div></div>`;
  });
  out.innerHTML = html;
  bindDelete(out);
});

// initial
loadLibrary();

// ---------- PWA service worker ----------
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
