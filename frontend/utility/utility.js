/* Utility Placement & Ability Analysis Engine — filters, run flow, demo rendering.
   Real backend: POST /api/utility (Python). Demo results are clearly badged until then. */
(function () {
  "use strict";

  var ABILITIES = {
    placeable: ["trapwire", "spycam", "cyber-cage", "trademark", "razorvine", "shear", "arc-rose", "toxic-screen"],
    recon: ["recon-bolt", "owl-drone", "guiding-light", "zero-point", "trailblazer", "spycam"],
    smoke: ["dark-cover", "nebula-dissipate", "poison-cloud", "sky-smoke", "cloudburst", "toxic-screen"],
    stall: ["razorvine", "shear", "slow-orb", "snake-bite", "gravity-well", "gravnet"],
    flash: ["curveball", "flashpoint", "flash-drive", "guiding-light", "paranoia"],
    projectile: ["paint-shells", "blast-pack", "shock-bolt", "frag-ment", "seize", "guided-salvo"],
  };
  var ZONE_NAMES = ["A Main choke", "A Link", "A Site", "Mid doors", "Mid vent", "B Lobby", "B Link", "B Site", "Attacker spawn exit", "Defender spawn cross"];

  var fClass = document.getElementById("fClass");
  var fAbility = document.getElementById("fAbility");
  fClass.addEventListener("change", function () {
    var list = ABILITIES[fClass.value] || [];
    fAbility.innerHTML = '<option value="">All abilities in class</option>' +
      list.map(function (a) { return '<option value="' + a + '">' + a + "</option>"; }).join("");
    fAbility.disabled = !fClass.value;
  });
  document.getElementById("fMinRounds").addEventListener("input", function (e) {
    document.getElementById("minRoundsVal").textContent = e.target.value;
  });

  var linked = C9.enforceGate();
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

  document.getElementById("runBtn").addEventListener("click", function () {
    showFilterMsg("");
    if (!C9.isLinked()) { C9.enforceGate(); return; }
    if (!C9.validateRequired(["fTeam", "fMap", "fSide", "fClass"])) {
      showFilterMsg("Please select the required filters: opponent team, map, side and utility class.");
      return;
    }
    var payload = {
      dataPath: C9.getDataPath(), dataFolder: C9.getFolderPick(), tool: "utility",
      team: val("fTeam"), map: val("fMap"), side: val("fSide"),
      agent: val("fAgent") || "all", abilityClass: val("fClass"), ability: val("fAbility") || "all",
      player: val("fPlayer") || "all", patch: val("fPatch") || "all", event: val("fEvent") || "all",
      range: val("fRange"), minRounds: +document.getElementById("fMinRounds").value,
      qualityOkOnly: document.getElementById("fQualityOk").checked,
    };
    var btn = this;
    btn.disabled = true;
    // Real backend first (fails fast until Python server runs on :8000), then demo.
    C9.callBackend("/api/utility", payload).then(function (resp) {
      C9.runProgress(btn, document.getElementById("progress"), function () {
        renderDemo(payload, !resp);
      });
    });
  });

  function renderDemo(p, isDemo) {
    var seedStr = [p.team, p.map, p.side, p.abilityClass, p.ability, p.agent, p.patch].join("|");
    var rnd = C9.seedFrom(seedStr);
    var rounds = Math.round(42 + rnd() * 90);
    var matches = Math.max(3, Math.round(rounds / (9 + rnd() * 8)));
    var topPct = Math.round(38 + rnd() * 40);
    var casts = Math.round(rounds * (1.1 + rnd() * 1.4));
    var abilityLabel = p.ability !== "all" ? p.ability : p.abilityClass + " utility";
    var agentLabel = p.agent !== "all" ? " (" + p.agent + ")" : "";

    document.getElementById("demoBadge").style.display = isDemo ? "" : "none";
    document.getElementById("insightText").innerHTML =
      "<b>" + p.team + "</b> uses <b>" + abilityLabel + "</b>" + agentLabel +
      " most often around the <b>" + ZONE_NAMES[Math.floor(rnd() * 4)] + "</b> zone on <b>" +
      p.map.charAt(0).toUpperCase() + p.map.slice(1) + "</b> (" + p.side + ") — present in <b>" +
      topPct + "% of rounds</b> (" + Math.round(rounds * topPct / 100) + "/" + rounds + " rounds).";

    document.getElementById("evidenceChips").innerHTML =
      chip(matches, "matches analyzed") + chip(rounds, "rounds") + chip(casts, "casts counted") +
      chip(topPct + "%", "top-zone round rate") + chip(p.patch === "all" ? "All patches" : "Patch " + p.patch, "patch filter");

    // schematic zones -> gaussian blobs
    var zones = [], used = [];
    for (var i = 0; i < 5; i++) {
      var zx = 0.12 + rnd() * 0.76, zy = 0.14 + rnd() * 0.72;
      zones.push({ x: zx, y: zy, w: 0.10 + rnd() * 0.10, amp: (i === 0 ? 1.0 : 0.45 + rnd() * 0.4) });
      used.push({ name: ZONE_NAMES[Math.floor(rnd() * ZONE_NAMES.length)], x: zx, y: zy });
    }
    var canvas = document.getElementById("heatCanvas");
    C9.drawHeatmap(canvas, seedStr, zones, 1.15);
    C9.attachHeatTip(canvas, document.getElementById("heatTip"), function (v) {
      return "≈ " + Math.round(v * topPct) + "% of rounds (demo)";
    });

    var rows = used.slice(0, 4).map(function (z, idx) {
      var pct = Math.max(6, Math.round(topPct * (idx === 0 ? 1 : 0.72 - idx * 0.16) * (0.85 + rnd() * 0.3)));
      return { name: z.name, pct: pct, roundsHit: Math.round(rounds * pct / 100), casts: Math.round(rounds * pct / 100 * (1 + rnd() * 1.6)) };
    });
    document.getElementById("zoneBars").innerHTML = rows.map(function (r) {
      return '<div class="bar-row"><span>' + r.name + '</span><div class="track"><div class="fill" style="width:' + r.pct + '%"></div></div><span class="val">' + r.pct + "%</span></div>";
    }).join("");
    document.getElementById("zoneTable").innerHTML = rows.map(function (r) {
      return "<tr><td>" + r.name + "</td><td>" + r.roundsHit + "</td><td>" + r.pct + "%</td><td>" + r.casts + "</td></tr>";
    }).join("");

    document.getElementById("antiStratText").textContent =
      "Suggested response (coach-editable): clear the " + rows[0].name + " setup with info utility before committing — " +
      p.team + " re-uses this zone in " + rows[0].pct + "% of " + p.side + " rounds on " + p.map +
      ". Default pressure elsewhere first, then trade the trap zone with a double-entry; keep a flash/recon charge for the re-clear.";

    var res = document.getElementById("results");
    res.classList.add("show");
    res.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function chip(v, label) { return '<span class="chip"><b>' + v + "</b> " + label + "</span>"; }
})();
