/*
 * Shared frontend logic — Cloud9 VALORANT Tactical Scouting
 *
 * BACKEND CONTRACT (implemented later in Python; single-pass streaming, O(n) per file):
 *   POST {apiBase}/api/validate-data  { path }                 -> { ok, layout:{val,meta,supplements}, seriesCount }
 *   POST {apiBase}/api/utility        { dataPath, team, map, side, agent, abilityClass, ability, patch, event, minRounds }
 *   POST {apiBase}/api/operator       { dataPath, team, map, side, weapon, player, agent, patch, ecoBand }
 *   POST {apiBase}/api/scout          { dataPath, team, mapFocus, patchWindow, tier, modules[] }
 * Until the backend is running, calls fail fast and pages render clearly-labelled DEMO results.
 */
"use strict";

const C9 = {
  apiBase: localStorage.getItem("c9_api_base") || "http://localhost:8000",
  lsKey: "c9_data_path",
};

C9.getDataPath = function () {
  const q = new URLSearchParams(location.search).get("data");
  if (q) { localStorage.setItem(C9.lsKey, q); return q; }
  return localStorage.getItem(C9.lsKey) || "";
};
C9.setDataPath = function (p) { localStorage.setItem(C9.lsKey, p); };
C9.clearDataPath = function () { localStorage.removeItem(C9.lsKey); localStorage.removeItem("c9_data_folder"); };

/* Folder picked via the native OS picker (browser never exposes the absolute path;
   the Python backend resolves it later via /api/pick-folder). */
C9.folderKey = "c9_data_folder";
C9.getFolderPick = function () {
  try {
    const stored = JSON.parse(localStorage.getItem(C9.folderKey) || "null");
    if (stored) return stored;
    const qf = new URLSearchParams(location.search).get("folder");
    if (qf) { const d = { name: qf }; localStorage.setItem(C9.folderKey, JSON.stringify(d)); return d; }
    return null;
  } catch (_) { return null; }
};
C9.setFolderPick = function (d) { localStorage.setItem(C9.folderKey, JSON.stringify(d)); };
C9.isLinked = function () { return !!C9.getDataPath() || !!C9.getFolderPick(); };
C9.linkedLabel = function () {
  var f = C9.getFolderPick();
  if (f && f.name) return f.name + (f.totalFiles ? "  ·  " + f.totalFiles + " files detected" : "");
  return C9.getDataPath();
};

/* Inspect a picked folder's relative file list for the expected GRID layout. */
C9.analyzeFolderFiles = function (fileList) {
  var files = Array.prototype.slice.call(fileList || []);
  var tops = {}, hasSeriesCsv = false, hasMetaCsv = false, valFiles = 0, suppFiles = 0;
  files.forEach(function (f) {
    var rel = f.webkitRelativePath || f.name || "";
    var parts = rel.split("/");
    var root = parts[0] || "";
    var second = parts[1] || "";
    if (root) tops[root] = (tops[root] || 0) + 1;
    if (second === "val" && /\.jsonl\.zst$/i.test(rel)) valFiles++;
    if (second === "val-ability-supplements" && /\.jsonl\.zst$/i.test(rel)) suppFiles++;
    if (/\/val\/series\.csv$/i.test(rel) || rel.indexOf("val/series.csv") !== -1) hasSeriesCsv = true;
    if (/\/meta\/[^/]+\.csv$/i.test(rel)) hasMetaCsv = true;
  });
  var rootName = Object.keys(tops).sort(function (a, b) { return tops[b] - tops[a]; })[0] || "";
  var layoutOk = hasSeriesCsv && hasMetaCsv && valFiles > 0;
  return {
    name: rootName,
    totalFiles: files.length,
    valFiles: valFiles,
    suppFiles: suppFiles,
    hasSeriesCsv: hasSeriesCsv,
    hasMetaCsv: hasMetaCsv,
    layoutOk: layoutOk,
    pickedAt: new Date().toISOString(),
  };
};

/* Validate a folder path typed by the user (frontend sanity only —
   the Python backend verifies the real folder layout on first run). */
C9.validatePathInput = function (raw) {
  const p = (raw || "").trim().replace(/\/+$/, "");
  if (!p) return { ok: false, level: "err", msg: "Data folder location is required — point to your local clone of the GRID data (the folder containing val/, meta/ and val-ability-supplements/)." };
  if (/\.(zst|jsonl|csv)$/i.test(p)) return { ok: false, level: "err", msg: "That looks like a file, not a folder. Point to the data FOLDER (e.g. …/C9/Data or …/stl-hackathon-2026-grid-starter)." };
  if (!p.includes("/") && !p.includes("\\")) return { ok: false, level: "err", msg: "Enter a full folder path, e.g. /Users/you/projects/C9/Data — you can copy it from Finder/Explorer (right-click folder → Copy as Path)." };
  const looksLikeData = /(^|\/)(Data|stl-hackathon-2026-grid-starter)(\/|$)/i.test(p);
  return {
    ok: true,
    level: looksLikeData ? "ok" : "warn",
    msg: looksLikeData
      ? "Folder linked. The Python backend will verify the layout (val/series.csv, meta/*.csv, val-ability-supplements/) on first run."
      : "Folder noted. It doesn't look like a standard data folder name — the backend will verify it contains val/, meta/ and val-ability-supplements/ on first run.",
  };
};

/* Update every .status-pill on the page. */
C9.refreshStatusPill = function (linked) {
  document.querySelectorAll(".status-pill").forEach(function (el) {
    el.classList.toggle("ok", !!linked);
    el.innerHTML = '<span class="dot"></span>' + (linked ? "Data linked" : "Data not linked");
  });
};

/* Wire a compulsory data-path form (home page + subpage gate banners).
   opts: { input, msg, linkedBox, pathOut, onLinked } */
C9.wireDataForm = function (opts) {
  const input = document.getElementById(opts.input);
  const msg = document.getElementById(opts.msg);
  const btn = document.getElementById(opts.button);
  if (!input || !btn) return;

  function showMsg(level, text) {
    if (!msg) return;
    msg.className = "msg show " + level;
    msg.textContent = text;
  }
  function markLinked(path) {
    C9.setDataPath(path);
    localStorage.removeItem(C9.folderKey); // manual path wins over an earlier folder pick
    C9.refreshStatusPill(true);
    if (opts.linkedBox) {
      const box = document.getElementById(opts.linkedBox);
      const out = document.getElementById(opts.pathOut);
      if (box) box.classList.add("show");
      if (out) out.textContent = path;
    }
    input.value = path;
    if (opts.onLinked) opts.onLinked(path);
  }
  btn.addEventListener("click", function () {
    const r = C9.validatePathInput(input.value);
    input.classList.toggle("error", !r.ok);
    input.classList.remove("shake"); void input.offsetWidth; // restart animation
    if (!r.ok) { input.classList.add("shake"); showMsg("err", r.msg); input.focus(); return; }
    markLinked(r.value || input.value.trim().replace(/\/+$/, ""));
    showMsg(r.level, r.msg);
  });
  input.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); btn.click(); } });
  input.addEventListener("input", function () { input.classList.remove("error"); });

  const existing = C9.getDataPath();
  if (existing) {
    input.value = existing;
    if (opts.linkedBox) {
      const box = document.getElementById(opts.linkedBox);
      const out = document.getElementById(opts.pathOut);
      if (box) box.classList.add("show");
      if (out) out.textContent = existing;
    }
    C9.refreshStatusPill(true);
    if (opts.onLinked) opts.onLinked(existing);
  } else if (C9.getFolderPick()) {
    C9.refreshStatusPill(true); // folder-picker link from an earlier visit
  }
  return { markLinked: markLinked, showMsg: showMsg };
};

/* Subpage gate: if no data folder linked (picker or manual path), reveal gate banner and disable Run buttons. */
C9.enforceGate = function () {
  if (C9.isLinked()) { C9.refreshStatusPill(true); return true; }
  C9.refreshStatusPill(false);
  const banner = document.querySelector(".gate-banner");
  if (banner) banner.style.display = "block";
  document.querySelectorAll(".btn-run").forEach(function (b) { b.disabled = true; });
  return false;
};

/* Try the real Python backend; resolve null on any failure (caller falls back to demo). */
C9.callBackend = async function (endpoint, payload) {
  try {
    const ctrl = new AbortController();
    // Long timeout: first run extracts (streams) whole series files server-side.
    // When no backend is running, loopback connection-refused returns immediately anyway.
    const t = setTimeout(function () { ctrl.abort(); }, 180000);
    const res = await fetch(C9.apiBase + endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    clearTimeout(t);
    if (!res.ok) return null;
    return await res.json();
  } catch (_) { return null; }
};

/* Deterministic demo seeding: same filters -> same demo numbers during UI review. */
C9.seedFrom = function (str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  return function () { h = Math.imul(h ^ (h >>> 15), 2246822519); h ^= h >>> 13; return ((h >>> 0) % 10000) / 10000; };
};

/* Required-field validation for filter forms. requiredIds: element ids that must be non-empty. */
C9.validateRequired = function (requiredIds) {
  let firstBad = null;
  requiredIds.forEach(function (id) {
    const el = document.getElementById(id);
    if (!el) return;
    const bad = !el.value || !el.value.trim();
    el.classList.toggle("error", bad);
    if (bad) {
      el.classList.remove("shake"); void el.offsetWidth; el.classList.add("shake");
      if (!firstBad) firstBad = el;
    }
  });
  if (firstBad) { firstBad.focus(); firstBad.scrollIntoView({ behavior: "smooth", block: "center" }); }
  return !firstBad;
};

/* Progress that starts immediately and finishes when the real request resolves. */
C9.beginProgress = function (btn, progressEl) {
  const steps = [
    "Verifying data folder layout…",
    "Streaming series files (single pass)…",
    "Joining rosters / meta tables…",
    "Aggregating rounds & zones…",
    "Building coach view…",
  ];
  btn.disabled = true;
  const bar = progressEl.querySelector("i");
  const txt = progressEl.querySelector(".step-txt");
  progressEl.classList.add("show");
  let i = 0;
  bar.style.width = "5%";
  txt.textContent = steps[0];
  const tick = setInterval(function () {
    i = (i + 1) % steps.length;
    txt.textContent = steps[i];
    const w = parseFloat(bar.style.width || "5");
    bar.style.width = Math.min(92, w + 3) + "%";
  }, 900);
  return {
    finish: function (done) {
      clearInterval(tick);
      bar.style.width = "100%";
      txt.textContent = "Done.";
      setTimeout(function () {
        progressEl.classList.remove("show");
        btn.disabled = false;
        bar.style.width = "0%";
        if (done) done();
      }, 320);
    },
  };
};

/* Fake-but-honest progress sequence while "backend" runs (also used for demo). */
C9.runProgress = function (btn, progressEl, done) {
  const steps = [
    "Verifying data folder layout…",
    "Streaming series files (single pass)…",
    "Joining rosters / meta tables…",
    "Aggregating rounds & zones…",
    "Building coach view…",
  ];
  btn.disabled = true;
  const bar = progressEl.querySelector("i");
  const txt = progressEl.querySelector(".step-txt");
  progressEl.classList.add("show");
  let i = 0;
  bar.style.width = "4%";
  const tick = setInterval(function () {
    i++;
    bar.style.width = Math.min(96, 4 + i * 19) + "%";
    txt.textContent = steps[Math.min(i, steps.length - 1)];
    if (i >= 5) {
      clearInterval(tick);
      bar.style.width = "100%";
      txt.textContent = "Done.";
      setTimeout(function () { progressEl.classList.remove("show"); btn.disabled = false; done(); }, 320);
    }
  }, 380);
};

/* Draw a value-noise style heatmap on a canvas over a schematic map bounds rectangle.
   zones: [{x,y (0..1), w, amp}] gaussian blobs. Returns {cellRounds} hover helper data. */
C9.drawHeatmap = function (canvas, seedStr, zones, maxVal) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const W = canvas.clientWidth || 640, H = Math.round(W * 0.62);
  canvas.width = W * dpr; canvas.height = H * dpr;
  canvas.style.height = H + "px";
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const rnd = C9.seedFrom(seedStr);
  const gw = 72, gh = 45, cw = W / gw, ch = H / gh;
  const grid = new Float32Array(gw * gh);
  zones.forEach(function (z) {
    for (let gy = 0; gy < gh; gy++) for (let gx = 0; gx < gw; gx++) {
      const dx = gx / gw - z.x, dy = gy / gh - z.y;
      const d2 = (dx * dx) / (z.w * z.w) + (dy * dy) / (z.w * 0.72 * z.w * 0.72);
      grid[gy * gw + gx] += z.amp * Math.exp(-d2 * 2.4) * (0.75 + rnd() * 0.35);
    }
  });
  // base map
  ctx.fillStyle = "#101c27"; ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = "rgba(147,165,181,.16)"; ctx.lineWidth = 1;
  for (let gx = 0; gx <= gw; gx += 6) { ctx.beginPath(); ctx.moveTo(gx * cw, 0); ctx.lineTo(gx * cw, H); ctx.stroke(); }
  for (let gy = 0; gy <= gh; gy += 5) { ctx.beginPath(); ctx.moveTo(0, gy * ch); ctx.lineTo(W, gy * ch); ctx.stroke(); }
  // site blocks (schematic)
  ctx.fillStyle = "rgba(236,232,225,.045)";
  ctx.fillRect(W * 0.04, H * 0.08, W * 0.2, H * 0.3);
  ctx.fillRect(W * 0.76, H * 0.62, W * 0.2, H * 0.3);
  ctx.fillStyle = "rgba(236,232,225,.55)";
  ctx.font = "700 15px 'Barlow Condensed',sans-serif";
  ctx.fillText("A", W * 0.125, H * 0.26); ctx.fillText("B", W * 0.845, H * 0.79);
  ctx.fillText("MID", W * 0.47, H * 0.52);
  // heat cells
  for (let gy = 0; gy < gh; gy++) for (let gx = 0; gx < gw; gx++) {
    const v = grid[gy * gw + gx] / maxVal;
    if (v < 0.06) continue;
    const a = Math.min(0.92, v * 0.95);
    ctx.fillStyle = v < 0.35 ? "rgba(0,90,180," + a + ")" : v < 0.65 ? "rgba(0,174,239," + a + ")" : "rgba(255,255,255," + a + ")";
    ctx.fillRect(gx * cw, gy * ch, cw + 0.5, ch + 0.5);
  }
  canvas._heat = { grid: grid, gw: gw, gh: gh, maxVal: maxVal, W: W, H: H };
  return canvas._heat;
};

/* Attach hover tooltip to a heatmap canvas. pctFn(v01)->display string */
C9.attachHeatTip = function (canvas, tipEl, pctFn) {
  canvas.addEventListener("mousemove", function (e) {
    const h = canvas._heat; if (!h) return;
    const r = canvas.getBoundingClientRect();
    const gx = Math.floor(((e.clientX - r.left) / r.width) * h.gw);
    const gy = Math.floor(((e.clientY - r.top) / r.height) * h.gh);
    if (gx < 0 || gy < 0 || gx >= h.gw || gy >= h.gh) { tipEl.style.display = "none"; return; }
    const v = h.grid[gy * h.gw + gx] / h.maxVal;
    tipEl.style.display = "block";
    tipEl.style.left = (e.clientX - r.left + 14) + "px";
    tipEl.style.top = (e.clientY - r.top + 12) + "px";
    tipEl.textContent = pctFn(Math.max(0, Math.min(1, v)));
  });
  canvas.addEventListener("mouseleave", function () { tipEl.style.display = "none"; });
};

/* ---------------- Choose Folder (native OS picker) ----------------
   Click flow: 1) ask the Python backend to open the OS dialog (returns the true
   absolute path — POST /api/pick-folder, no timeout: the human picks at leisure).
   2) If no backend is running yet, fall back to the browser's directory picker
   (<input webkitdirectory> → Finder/Explorer). Browsers never expose the absolute
   path from that picker, so we validate the folder layout from relative paths and
   let the backend resolve the real path on first run. */
C9.pickFolderViaBackend = async function () {
  try {
    const res = await fetch(C9.apiBase + "/api/pick-folder", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    if (!res.ok) return null;
    const j = await res.json();
    return j && j.path ? j.path : null;
  } catch (_) { return null; } // connection refused etc. -> browser picker fallback
};

C9.announceLinked = function (label) {
  C9.refreshStatusPill(true);
  window.dispatchEvent(new CustomEvent("c9-linked", { detail: { label: label } }));
};

C9.initFolderPickers = function () {
  C9.refreshStatusPill(C9.isLinked()); // correct pill state on every page load
  document.querySelectorAll("[data-choose-folder]").forEach(function (btn) {
    const input = document.getElementById(btn.getAttribute("data-target"));
    const msgEl = document.getElementById(btn.getAttribute("data-msg") || "");
    function showMsg(level, text) {
      if (!msgEl) return;
      msgEl.className = "msg show " + level;
      msgEl.textContent = text;
    }
    btn.addEventListener("click", async function () {
      btn.disabled = true;
      const backendPath = await C9.pickFolderViaBackend();
      btn.disabled = false;
      if (backendPath) {
        C9.setDataPath(backendPath);
        showMsg("ok", "Folder linked: " + backendPath + " — the backend will verify the layout on first run.");
        C9.announceLinked(backendPath);
        return;
      }
      if (input) input.click(); // native Finder/Explorer directory picker
    });
    if (!input) return;
    input.addEventListener("change", function () {
      if (!input.files || !input.files.length) return; // user cancelled — stay gated, no error
      const info = C9.analyzeFolderFiles(input.files);
      if (!info.name) { showMsg("err", "No folder detected. Please select the data folder itself (the one containing val/, meta/, val-ability-supplements/)."); return; }
      C9.setFolderPick(info);
      if (info.layoutOk) {
        showMsg("ok", "Folder \"" + info.name + "\" linked — GRID layout detected (" +
          info.valFiles + " series feeds" + (info.suppFiles ? ", " + info.suppFiles + " ability supplements" : "") +
          ", " + info.totalFiles + " files total). The backend resolves the full path from this selection on first run.");
      } else {
        showMsg("warn", "Folder \"" + info.name + "\" selected (" + info.totalFiles + " files) but the expected layout wasn't fully detected " +
          "(need val/series.csv, val/*.zst feeds and meta/*.csv). You can still continue — the backend will verify on first run, " +
          "or pick again / use the manual path below.");
      }
      C9.announceLinked(C9.linkedLabel());
      input.value = ""; // allow re-picking the same folder
    });
  });
};
document.addEventListener("DOMContentLoaded", C9.initFolderPickers);

/* Populate every team dropdown ([data-team-select]) with the full Val team list
   (window.C9_TEAMS from js/teams.js, generated from meta/teams.csv — 158 teams).
   Falls back silently to the hardcoded options if teams.js failed to load. */
C9.populateTeamSelects = function () {
  var teams = window.C9_TEAMS || [];
  if (!teams.length) return;
  document.querySelectorAll("select[data-team-select]").forEach(function (sel) {
    var placeholder = "";
    var first = sel.querySelector("option");
    if (first && first.value === "") placeholder = first.textContent;
    var current = sel.value;
    sel.innerHTML = "";
    if (placeholder) {
      var ph = document.createElement("option");
      ph.value = ""; ph.textContent = placeholder;
      sel.appendChild(ph);
    }
    teams.forEach(function (name) {
      var o = document.createElement("option");
      o.value = name; o.textContent = name;
      sel.appendChild(o);
    });
    if (current && teams.indexOf(current) !== -1) sel.value = current;
  });

  // Combobox team pickers: typing opens a live-filtered dropdown under the input;
  // options are every team whose name contains the typed characters.
  document.querySelectorAll("input[data-team-search]").forEach(function (inp) {
    var sel = document.getElementById(inp.getAttribute("data-team-search"));
    if (!sel || sel.dataset.comboWired) return;
    sel.dataset.comboWired = "1";
    var all = (window.C9_TEAMS || []).slice();
    if (!all.length) {
      Array.prototype.forEach.call(sel.options, function (o) { if (o.value) all.push(o.value); });
    }
    if (!all.length) return;
    sel.style.display = "none";
    var wrap = document.createElement("div");
    wrap.className = "team-combo";
    inp.parentElement.insertBefore(wrap, inp);
    wrap.appendChild(inp);
    var list = document.createElement("div");
    list.className = "team-combo-list";
    list.id = sel.id + "List";
    list.setAttribute("role", "listbox");
    wrap.appendChild(list);
    inp.setAttribute("role", "combobox");
    inp.setAttribute("aria-expanded", "false");
    inp.setAttribute("aria-controls", list.id);
    inp.setAttribute("aria-autocomplete", "list");
    inp.setAttribute("autocomplete", "off");
    var hi = -1, currentItems = [];
    function hide() { list.style.display = "none"; inp.setAttribute("aria-expanded", "false"); }
    function markHi() {
      Array.prototype.forEach.call(list.children, function (c, i) { c.classList.toggle("hl", i === hi); });
      var elx = list.children[hi];
      if (elx && elx.scrollIntoView) elx.scrollIntoView({ block: "nearest" });
    }
    function renderList() {
      var q = inp.value.trim().toLowerCase();
      var items = (q && q !== sel.value.toLowerCase())
        ? all.filter(function (n) { return n.toLowerCase().indexOf(q) !== -1; }) : all;
      currentItems = items;
      hi = items.length ? 0 : -1;
      list.innerHTML = "";
      if (!items.length) {
        var e = document.createElement("div");
        e.className = "team-combo-empty";
        e.textContent = "No teams match \u201c" + inp.value.trim() + "\u201d";
        list.appendChild(e);
      }
      items.forEach(function (name, idx) {
        var d = document.createElement("div");
        d.className = "team-combo-item" + (idx === hi ? " hl" : "");
        d.setAttribute("role", "option");
        d.textContent = name;
        d.addEventListener("mousedown", function (ev) { ev.preventDefault(); pick(name); });
        d.addEventListener("mouseenter", function () { hi = idx; markHi(); });
        list.appendChild(d);
      });
      list.style.display = "block";
      inp.setAttribute("aria-expanded", "true");
    }
    function pick(name) {
      sel.value = name;
      inp.value = name;
      hide();
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
    inp.addEventListener("focus", renderList);
    inp.addEventListener("click", renderList);
    inp.addEventListener("input", renderList);
    inp.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (list.style.display === "none") { renderList(); return; }
        hi = e.key === "ArrowDown" ? Math.min(currentItems.length - 1, hi + 1) : Math.max(0, hi - 1);
        markHi();
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (hi >= 0 && currentItems[hi]) pick(currentItems[hi]);
        else if (currentItems.length === 1) pick(currentItems[0]);
      } else if (e.key === "Escape") { hide(); }
    });
    inp.addEventListener("blur", function () { setTimeout(hide, 120); });
  });
};
document.addEventListener("DOMContentLoaded", C9.populateTeamSelects);

/* Real-backend heatmap: draw a values grid (rows x cols counts) + optional setup pins.
   setups: [{id, rank, cx, cy (0..1 fractions), pct}] — pin click handled by caller
   via canvas._setupPts ([{id,x,y}] in CSS pixels).
   opts: { transparent: skip base fill/site blocks (minimap image underneath),
           fitStage: size canvas to its laid-out box instead of rows/cols aspect,
           smooth: render soft radial heat glow instead of sharp grid blocks,
           showHeat: false hides the density layer (default true),
           drawPins: false skips canvas pins when SVG renders interactive pins } */
C9.drawHeatGrid = function (canvas, grid, setups, selectedId, opts) {
  opts = opts || {};
  const rows = grid.length, cols = grid[0] ? grid[0].length : 0;
  if (!cols || !rows) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const W = canvas.clientWidth || 640;
  const H = opts.fitStage ? (canvas.clientHeight || Math.round(W * rows / cols)) : Math.round(W * rows / cols);
  canvas.width = W * dpr; canvas.height = H * dpr;
  if (!opts.fitStage) canvas.style.height = H + "px";
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  let max = 1;
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) max = Math.max(max, grid[y][x]);
  if (!opts.transparent) { ctx.fillStyle = "#101c27"; ctx.fillRect(0, 0, W, H); }
  const cw = W / cols, ch = H / rows;
  if (opts.showHeat !== false) {
    if (opts.smooth) {
      const rad = Math.max(cw, ch) * 1.85;
      for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
        const v = grid[y][x];
        if (!v) continue;
        const t = Math.pow(v / max, 0.72);
        const cx = (x + 0.5) * cw, cy = (y + 0.5) * ch;
        const a = Math.min(0.62, 0.14 + t * 0.48);
        const rgb = t < 0.35 ? "0,90,180" : t < 0.7 ? "0,174,239" : "255,255,255";
        const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad);
        g.addColorStop(0, "rgba(" + rgb + "," + a + ")");
        g.addColorStop(0.55, "rgba(" + rgb + "," + (a * 0.45) + ")");
        g.addColorStop(1, "rgba(" + rgb + ",0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.fill();
      }
    } else {
      for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
        const v = grid[y][x];
        if (!v) continue;
        const t = v / max;
        const a = Math.min(0.92, 0.18 + t * 0.78);
        ctx.fillStyle = t < 0.35 ? "rgba(0,90,180," + a + ")" : t < 0.7 ? "rgba(0,174,239," + a + ")" : "rgba(255,255,255," + a + ")";
        ctx.fillRect(x * cw, y * ch, cw + 0.5, ch + 0.5);
      }
    }
  }
  if (opts.points && opts.points.length) {
    ctx.fillStyle = "rgba(255,255,255,.55)";
    opts.points.forEach(function (p) { ctx.fillRect(p[0] * W - 1, p[1] * H - 1, 2, 2); });
  }
  if (!opts.transparent) {
    ctx.fillStyle = "rgba(236,232,225,.05)";
    ctx.fillRect(W * 0.04, H * 0.08, W * 0.2, H * 0.3);
    ctx.fillRect(W * 0.76, H * 0.62, W * 0.2, H * 0.3);
    ctx.fillStyle = "rgba(236,232,225,.55)";
    ctx.font = "700 15px 'Barlow Condensed',sans-serif";
    ctx.fillText("A", W * 0.125, H * 0.26); ctx.fillText("B", W * 0.845, H * 0.79);
    ctx.fillText("MID", W * 0.47, H * 0.52);
  }
  canvas._setupPts = [];
  if (opts.drawPins === false) return;
  (setups || []).forEach(function (s) {
    const x = s.cx * W, y = s.cy * H, sel = s.id === selectedId;
    const r = sel ? 17 : 12;
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = sel ? "#00aeef" : "#0f1923"; ctx.fill();
    ctx.lineWidth = sel ? 3 : 2; ctx.strokeStyle = "#fff"; ctx.stroke();
    ctx.fillStyle = "#fff";
    ctx.font = "700 " + (sel ? 15 : 13) + "px 'Barlow Condensed',sans-serif";
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(String(s.rank), x, y + 1);
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
    const label = Math.round(s.pct) + "%";
    ctx.font = "600 12px 'Barlow',sans-serif";
    const tw = ctx.measureText(label).width;
    ctx.fillStyle = "rgba(11,20,29,.85)";
    ctx.fillRect(x + r + 4, y - 9, tw + 10, 18);
    ctx.fillStyle = "#d9f3ff";
    ctx.fillText(label, x + r + 9, y + 4);
    canvas._setupPts.push({ id: s.id, x: x, y: y });
  });
};

/* Player dropdowns populate per selected team via GET /api/players.
   Falls back to the static options when the backend is not running (demo preview). */
C9.wirePlayerSelects = function () {
  document.querySelectorAll("select#fPlayer").forEach(function (sel) {
    var field = sel.closest(".field");
    var teamSel = field ? field.parentElement.querySelector("select[data-team-select]") : null;
    if (!teamSel) teamSel = document.querySelector("select[data-team-select]");
    if (!teamSel) return;
    function loadForTeam() {
      var team = teamSel.value;
      if (!team) return;
      fetch(C9.apiBase + "/api/players?team=" + encodeURIComponent(team))
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          if (!j || !j.players || !j.players.length) return;
          var cur = sel.value;
          sel.innerHTML = "";
          var ph = document.createElement("option");
          ph.value = ""; ph.textContent = "All players";
          sel.appendChild(ph);
          j.players.forEach(function (p) {
            var o = document.createElement("option");
            o.value = p.name; o.textContent = p.name;
            sel.appendChild(o);
          });
          if (cur) sel.value = cur;
        })
        .catch(function () { /* backend offline: keep static options */ });
    }
    teamSel.addEventListener("change", loadForTeam);
    if (teamSel.value) loadForTeam();
  });
};
document.addEventListener("DOMContentLoaded", C9.wirePlayerSelects);
