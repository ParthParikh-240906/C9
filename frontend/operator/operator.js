/* Operator Tendency & Sniper Profiler — filters, run flow, demo rendering.
   Real backend: POST /api/operator (Python). Demo results clearly badged until then. */
(function () {
  "use strict";

  C9.enforceGate();
  C9.wireDataForm({
    input: "gateInput", button: "gateBtn", msg: "gateMsg",
    onLinked: function () {
      document.getElementById("gateBanner").style.display = "none";
      document.querySelectorAll(".btn-run").forEach(function (b) { b.disabled = false; });
    },
  });
  window.addEventListener("c9-linked", function () {
    document.getElementById("gateBanner").style.display = "none";
    document.querySelectorAll(".btn-run").forEach(function (b) { b.disabled = false; });
  });

  function val(id) { return document.getElementById(id).value.trim(); }
  function showFilterMsg(t) {
    var m = document.getElementById("filterMsg");
    m.textContent = t; m.classList.toggle("show", !!t);
  }
  function chip(v, label) { return '<span class="chip"><b>' + v + "</b> " + label + "</span>"; }
  function barRow(name, pct) {
    return '<div class="bar-row"><span>' + name + '</span><div class="track"><div class="fill" style="width:' +
      pct + '%"></div></div><span class="val">' + pct + "%</span></div>";
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  document.getElementById("runBtn").addEventListener("click", function () {
    showFilterMsg("");
    if (!C9.isLinked()) { C9.enforceGate(); return; }
    if (!C9.validateRequired(["fTeam", "fMap", "fSide", "fWeapon"])) {
      showFilterMsg("Please select the required filters: opponent team, map, side and weapon.");
      return;
    }
    var buckets = Array.prototype.map.call(
      document.querySelectorAll(".bucket:checked"),
      function (c) { return c.value; }
    );
    if (!buckets.length) { showFilterMsg("Select at least one round-time bucket to profile."); return; }

    var payload = {
      dataPath: C9.getDataPath(), dataFolder: C9.getFolderPick(), tool: "operator",
      team: val("fTeam"), map: val("fMap"), side: val("fSide"), weapon: val("fWeapon"),
      player: val("fPlayer") || "primary", agent: val("fAgent") || "all",
      patch: val("fPatch") || "all", eco: val("fEco"), buckets: buckets,
    };
    var btn = this;
    var begun = C9.beginProgress(btn, document.getElementById("progress"));
    C9.callBackend("/api/operator", payload).then(function (resp) {
      begun.finish(function () {
        if (resp && resp.ok && resp.buckets) renderReal(payload, resp);
        else renderDemo(payload, true);
      });
    }).catch(function () {
      begun.finish(function () { renderDemo(payload, true); });
    });
  });

  /* Heatmap state + result-section Operator/Odin toggles.
     Both toggles are on by default (weapon=both); deselecting one re-runs
     the profile with only the other weapon. */
  var lastResp = null;
  var lastPayload = null;
  var BUCKET_DEFS = [
    { key: "0-20", canvas: "heat0", bg: "mapBg0", note: "bucketNote0", label: "Opening top-zone<br>0–20s setup rate" },
    { key: "20-40", canvas: "heat1", bg: "mapBg1", note: "bucketNote1", label: "Mid-round top-zone<br>20–40s setup rate" },
    { key: "40+", canvas: "heat2", bg: "mapBg2", note: "bucketNote2", label: "Late-round top-zone<br>40s+ setup rate" },
  ];
  function zeroGrid() {
    var g = [];
    for (var gy = 0; gy < 48; gy++) { var row = []; for (var gx = 0; gx < 48; gx++) row.push(0); g.push(row); }
    return g;
  }
  /* Smooth heat (orange→red→yellow radial glow over the minimap) with
     numbered cluster pins + % labels — C9.drawHeatGrid draws pin number and
     pct label beside each cluster, same as the Utility engine. */
  function drawAllBuckets() {
    if (!lastResp) return;
    BUCKET_DEFS.forEach(function (d) {
      var cv = document.getElementById(d.canvas);
      if (!cv) return;
      var b = (lastResp.buckets || {})[d.key] || null;
      var grid = b && b.grid ? b.grid.values : zeroGrid();
      var clusters = b ? (b.clusters || []) : [];
      C9.drawHeatGrid(cv, grid, clusters, clusters.length ? clusters[0].id : null,
        { transparent: true, fitStage: true, smooth: true });
    });
  }

  /* Result-section weapon toggles: both on by default. Deselecting one
     re-runs the same profile with only the other weapon (≥1 always on). */
  function syncWeaponToggles(weapon, perWeapon) {
    var opOn = weapon === "operator" || weapon === "both" || !weapon;
    var odinOn = weapon === "odin" || weapon === "both" || !weapon;
    var tOp = document.getElementById("wpToggleOperator");
    var tOd = document.getElementById("wpToggleOdin");
    if (tOp) tOp.classList.toggle("active", opOn);
    if (tOd) tOd.classList.toggle("active", odinOn);
    var cOp = document.getElementById("wpCountOperator");
    var cOd = document.getElementById("wpCountOdin");
    if (cOp) cOp.textContent = perWeapon && perWeapon.operator ? perWeapon.operator.rounds + " rds" : "";
    if (cOd) cOd.textContent = perWeapon && perWeapon.odin ? perWeapon.odin.rounds + " rds" : "";
  }
  function onWeaponToggle(which) {
    if (!lastPayload) return;
    var tOp = document.getElementById("wpToggleOperator");
    var tOd = document.getElementById("wpToggleOdin");
    var opOn = tOp ? tOp.classList.contains("active") : true;
    var odinOn = tOd ? tOd.classList.contains("active") : true;
    if (which === "operator") opOn = !opOn; else odinOn = !odinOn;
    if (!opOn && !odinOn) return; // keep at least one weapon selected
    if (tOp) tOp.classList.toggle("active", opOn);
    if (tOd) tOd.classList.toggle("active", odinOn);
    var payload = {};
    Object.keys(lastPayload).forEach(function (k) { payload[k] = lastPayload[k]; });
    payload.weapon = opOn && odinOn ? "both" : (opOn ? "operator" : "odin");
    lastPayload = payload;
    var btn = document.getElementById("runBtn");
    var begun = C9.beginProgress(btn, document.getElementById("progress"));
    C9.callBackend("/api/operator", payload).then(function (resp) {
      begun.finish(function () {
        if (resp && resp.ok && resp.buckets) renderReal(payload, resp);
        else renderDemo(payload, true);
      });
    }).catch(function () {
      begun.finish(function () { renderDemo(payload, true); });
    });
  }
  var wpOpEl = document.getElementById("wpToggleOperator");
  var wpOdEl = document.getElementById("wpToggleOdin");
  if (wpOpEl) wpOpEl.addEventListener("click", function () { onWeaponToggle("operator"); });
  if (wpOdEl) wpOdEl.addEventListener("click", function () { onWeaponToggle("odin"); });

  function renderReal(p, resp) {
    document.getElementById("demoBadge").style.display = "none";
    var ev = resp.evidence || {};
    var weaponName = ev.weapon === "odin" ? "Odin" : (ev.weapon === "both" ? "Operator/Odin" : "Operator");
    var scoped = ev.scopedHolder || ev.primaryHolder || {};
    var primary = ev.primaryHolder || {};
    var primaryShare = (scoped.share != null ? scoped.share : primary.share) || 0;

    var insightEl = document.getElementById("insightText");
    insightEl.textContent = resp.insight || "";

    document.getElementById("evidenceChips").innerHTML =
      chip(ev.rounds, "rounds analyzed") + chip(ev.opRounds, weaponName + " rounds") +
      chip(ev.buyRate + "%", "buy rate") + chip(primaryShare + "%", "scoped-holder share") +
      chip(ev.matches, "matches");

    lastResp = resp;
    lastPayload = p;
    var bucketDefs = BUCKET_DEFS;
    var firstBucket = null;
    bucketDefs.forEach(function (d) {
      var b = (resp.buckets || {})[d.key];
      d.data = b || null;
      if (!firstBucket && b && b.clusters && b.clusters.length) {
        firstBucket = b.clusters[0];
        firstBucket._bucketLabel = d.label;
      }
      var note = document.getElementById(d.note);
      if (note) {
        if (!b) {
          note.textContent = "bucket not requested";
        } else {
          var legend = (b.clusters || []).slice(0, 5).map(function (c) {
            return "#" + c.rank + " " + (c.zoneName || "zone") + " " + Math.round(c.pct) + "%";
          }).join(" · ");
          note.textContent = b.sampledRounds + "/" + b.totalHolderRounds + " holder rounds sampled" +
            (legend ? " — " + legend : "");
        }
      }
    });
    var earlyTop = ((resp.buckets || {})["0-20"] || {}).clusters;
    var topZone = (earlyTop && earlyTop.length ? earlyTop[0] : firstBucket);
    var fwd = resp.aggression || {};
    document.getElementById("statCards").innerHTML =
      statCard(ev.buyRate + "%", weaponName + " buy rate<br>" + ev.opRounds + " of " + ev.rounds + " rounds") +
      statCard(esc(scoped.name || "—"), "Scoped holder · " + esc(scoped.agent || "")) +
      statCard(topZone ? topZone.pct + "%" : "—", topZone
        ? ("Top zone" + (topZone.zoneName ? " · " + esc(topZone.zoneName) : "") + "<br>" + (topZone._bucketLabel || bucketDefs[0].label))
        : "No repeated zone<br>in sampled rounds") +
      statCard(fwd.sampledRounds ? fwd.forwardPct + "%" : "n/a",
        "Forward-setup proxy<br>vs same-round teammates (" + (fwd.sampledRounds || 0) + " rounds)");

    var holders = resp.holders || [];
    document.getElementById("holderBars").innerHTML = holders.length
      ? holders.map(function (h) {
          var ag = h.agents && h.agents.length ? " (" + esc(h.agents[0].agent) + ")" : "";
          return barRow(esc(h.player) + ag, Math.round(h.share));
        }).join("")
      : '<p class="hint">No ' + weaponName + ' holders in this sample.</p>';

    var eco = resp.eco || [];
    document.getElementById("ecoBars").innerHTML = eco.length
      ? eco.map(function (e) { return barRow(esc(e.label), Math.round(e.pct)); }).join("")
      : '<p class="hint">No economy context in this sample.</p>';

    var hs = resp.holderShifts || {};
    document.getElementById("afterLossTable").innerHTML = (resp.afterLoss || []).map(function (a) {
      return "<tr><td>" + esc(a.label) + "</td><td>" + a.pct + "% (" + a.count + ")</td></tr>";
    }).join("") + (hs.total
      ? "<tr><td colspan=\"2\" style=\"color:var(--muted)\">Next round after ANY holder round (" + hs.total + " rounds): " +
        "same " + hs.samePct + "% · swap " + hs.swapPct + "% · none " + hs.nonePct + "%" +
        (ev.transferRounds ? " · mid-round transfer " + ev.transferRounds + " rounds" : "") + "</td></tr>"
      : "");

    document.getElementById("antiStratText").textContent = resp.antiStrat || "";
    var methodEl = document.getElementById("methodNote");
    if (methodEl && resp.methodology) {
      methodEl.textContent = "How calculated — Forward proxy: " + resp.methodology.forward +
        " Holder shift: " + resp.methodology.holderShift +
        " Transfer: " + resp.methodology.transfer +
        " Heatmap: " + (resp.methodology.heatmap || "");
    }

    var mapSlug = (ev.map || p.map || "").toLowerCase();
    bucketDefs.forEach(function (d) {
      var img = document.getElementById(d.bg);
      if (img && mapSlug) img.src = "../assets/maps/" + mapSlug + ".png";
    });
    syncWeaponToggles(ev.weapon, ev.perWeapon);
    bucketDefs.forEach(function (d) {
      var img = document.getElementById(d.bg);
      if (img) { img.onload = drawAllBuckets; img.onerror = drawAllBuckets; }
    });

    var res = document.getElementById("results");
    res.classList.add("show");
    requestAnimationFrame(drawAllBuckets);
    res.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderDemo(p, isDemo) {
    lastPayload = p;
    syncWeaponToggles(p.weapon, null);
    var weaponName = p.weapon === "odin" ? "Odin" : (p.weapon === "both" ? "Operator/Odin" : "Operator");
    var seedStr = [p.team, p.map, p.side, p.weapon, p.player, p.agent, p.patch].join("|");
    var rnd = C9.seedFrom(seedStr);
    var rounds = Math.round(48 + rnd() * 110);
    var opRounds = Math.max(6, Math.round(rounds * (0.18 + rnd() * 0.5)));
    var buyRate = Math.round((opRounds / rounds) * 100);
    var primaryName = p.player !== "primary" ? p.player : ["melissa", "daiki", "Tok1o", "srN"][Math.floor(rnd() * 4)];
    var primaryAgent = p.agent !== "all" ? p.agent : ["jett", "chamber", "yoru", "neon"][Math.floor(rnd() * 4)];
    var primaryShare = Math.round(52 + rnd() * 38);
    var earlyPct = Math.round(48 + rnd() * 42);   // % of Op rounds in early top zone
    var forwardPct = Math.round(30 + rnd() * 55); // aggression proxy

    document.getElementById("demoBadge").style.display = isDemo ? "" : "none";
    document.getElementById("insightText").innerHTML =
      "<b>" + p.team + "</b>'s primary " + weaponName + " player <b>(" + primaryName + " · " + primaryAgent + ")</b> holds " +
      weaponName + " in <b>" + primaryShare + "%</b> of the team's " + weaponName + " rounds on <b>" +
      p.map.charAt(0).toUpperCase() + p.map.slice(1) + "</b> (" + p.side + "), setting up <b>forward</b> in the opening 20s in <b>" +
      forwardPct + "%</b> of those rounds.";

    document.getElementById("evidenceChips").innerHTML =
      chip(rounds, "rounds analyzed") + chip(opRounds, weaponName + " rounds") +
      chip(buyRate + "%", "buy rate") + chip(primaryShare + "%", "primary-holder share");

    document.getElementById("statCards").innerHTML =
      statCard(buyRate + "%", weaponName + " buy rate<br>" + opRounds + " of " + rounds + " rounds") +
      statCard(primaryName, "Primary holder · " + primaryAgent) +
      statCard(earlyPct + "%", "Opening top-zone<br>0–20s setup rate") +
      statCard(forwardPct + "%", "Forward-setup proxy<br>vs team defender median");

    var holders = [
      { name: primaryName + " (" + primaryAgent + ")", share: primaryShare },
      { name: p.player !== "primary" ? "secondary holder" : ["conir", "lissA", "allie"][Math.floor(rnd() * 3)], share: Math.round((100 - primaryShare) * (0.45 + rnd() * 0.3)) },
      { name: "rest of roster", share: 0 },
    ];
    holders[2].share = Math.max(2, 100 - holders[0].share - holders[1].share);
    document.getElementById("holderBars").innerHTML = holders.map(function (h) { return barRow(h.name, h.share); }).join("");

    // Three bucket heatmaps with drifting hotspots (forward early -> passive late story, seeded)
    var baseX = 0.2 + rnd() * 0.55, baseY = 0.25 + rnd() * 0.5;
    var maps = [
      { id: "heat0", cx: baseX, cy: baseY, amp: 1.0 },
      { id: "heat1", cx: baseX + (rnd() - 0.5) * 0.22, cy: baseY + (rnd() - 0.5) * 0.2, amp: 0.72 },
      { id: "heat2", cx: baseX + (rnd() - 0.5) * 0.3, cy: baseY + (rnd() - 0.5) * 0.26, amp: 0.5 },
    ];
    maps.forEach(function (m, i) {
      var cv = document.getElementById(m.id);
      C9.drawHeatmap(cv, seedStr + m.id, [
        { x: m.cx, y: m.cy, w: 0.16, amp: m.amp },
        { x: 0.15 + rnd() * 0.7, y: 0.15 + rnd() * 0.7, w: 0.13, amp: m.amp * 0.45 },
      ], 1.1);
    });

    var eco = [
      ["Full-buy", Math.round(55 + rnd() * 35)],
      ["Force-buy", 0], ["Eco / half-buy", 0],
    ];
    eco[1][1] = Math.round((100 - eco[0][1]) * (0.55 + rnd() * 0.3));
    eco[2][1] = Math.max(2, 100 - eco[0][1] - eco[1][1]);
    document.getElementById("ecoBars").innerHTML = eco.map(function (e) { return barRow(e[0], e[1]); }).join("");

    document.getElementById("afterLossTable").innerHTML =
      "<tr><td>Re-buys " + weaponName + " next round</td><td>" + Math.round(35 + rnd() * 45) + "%</td></tr>" +
      "<tr><td>Ops on a different player</td><td>" + Math.round(15 + rnd() * 30) + "%</td></tr>" +
      "<tr><td>No " + weaponName + " next round</td><td>" + Math.round(10 + rnd() * 30) + "%</td></tr>";

    document.getElementById("antiStratText").textContent =
      "Suggested response (coach-editable): " + primaryName + "'s forward opening setup (" + forwardPct +
      "% forward proxy) punishes greedy defaults — open with info utility / double-peek trades on their side of the map, " +
      "or default away and re-take once the " + weaponName + " has shown. After a won trade on the holder, expect a " +
      "re-buy or holder swap next round — play the numbers, don't dry-peek the same angle.";

    var res = document.getElementById("results");
    res.classList.add("show");
    res.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function statCard(v, label) { return '<div class="stat-card"><b>' + v + "</b><span>" + label + "</span></div>"; }
})();
