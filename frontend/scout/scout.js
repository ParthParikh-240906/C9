/* Automated Pro Tier Tactical Scouting Tool — report setup, run flow, demo rendering.
   Real backend: POST /api/scout (Python). Demo report clearly badged until then. */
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

  var MAPS = ["haven", "lotus", "split", "ascent", "pearl", "bind", "sunset", "icebox", "fracture", "corrode", "breeze", "abyss"];
  var AGENTS = ["jett", "sova", "omen", "killjoy", "cypher", "viper", "astra", "skye", "kayo", "raze", "chamber", "fade", "neon", "vyse", "breach", "yoru"];
  var PLAYERS = ["melissa", "srN", "conir", "lissA", "bizerra", "daiki", "allie", "Tok1o", "jelly", "isaa"];

  function val(id) { return document.getElementById(id).value.trim(); }
  function showFilterMsg(t) {
    var m = document.getElementById("filterMsg");
    m.textContent = t; m.classList.toggle("show", !!t);
  }
  function chip(v, label) { return '<span class="chip"><b>' + v + "</b> " + label + "</span>"; }
  function barRow(name, pct, valLabel) {
    return '<div class="bar-row"><span>' + name + '</span><div class="track"><div class="fill" style="width:' +
      pct + '%"></div></div><span class="val">' + (valLabel || pct + "%") + "</span></div>";
  }
  function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

  document.getElementById("runBtn").addEventListener("click", function () {
    showFilterMsg("");
    if (!C9.isLinked()) { C9.enforceGate(); return; }
    if (!C9.validateRequired(["fTeam", "fTier"])) {
      showFilterMsg("Please select the required filters: opponent team and tournament tier.");
      return;
    }
    var modules = Array.prototype.map.call(
      document.querySelectorAll(".mod:checked"),
      function (c) { return c.value; }
    );
    if (!modules.length) { showFilterMsg("Select at least one report module."); return; }

    var payload = {
      dataPath: C9.getDataPath(), dataFolder: C9.getFolderPick(), tool: "scout",
      team: val("fTeam"), tier: val("fTier"), mapFocus: val("fMapFocus") || "all",
      patchWindow: val("fPatchWindow"), formWindow: val("fForm"), compare: val("fCompare"),
      modules: modules,
    };
    var btn = this;
    btn.disabled = true;
    C9.callBackend("/api/scout", payload).then(function (resp) {
      C9.runProgress(btn, document.getElementById("progress"), function () {
        renderDemo(payload, !resp);
      });
    });
  });

  document.getElementById("exportBtn").addEventListener("click", function () {
    var m = document.getElementById("exportMsg");
    m.textContent = "One-pager export is provided by the Python backend (POST /api/scout/export) once it is running — the report above is the same content it will render.";
    m.classList.add("show");
  });

  function has(modules, name) { return modules.indexOf(name) >= 0; }

  function renderDemo(p, isDemo) {
    var rnd = C9.seedFrom([p.team, p.tier, p.mapFocus, p.patchWindow, p.modules.join(",")].join("|"));
    var seriesN = Math.round(8 + rnd() * 30);
    var mapsN = p.mapFocus !== "all" ? 1 : Math.round(14 + rnd() * 26);
    var utilPct = Math.round(42 + rnd() * 36);
    var opBuy = Math.round(22 + rnd() * 48);
    var holder = PLAYERS[Math.floor(rnd() * PLAYERS.length)];

    document.getElementById("demoBadge").style.display = isDemo ? "" : "none";
    document.getElementById("reportTitle").innerHTML =
      "Scouting report — <span class='accent'>" + p.team + "</span>";
    document.getElementById("reportHeadline").innerHTML =
      "<b>" + p.team + "</b> profiled over <b>" + seriesN + " series / " + mapsN + " maps</b> (" + p.tier + "). " +
      "Strongest tendency: placeable utility anchored on one zone in <b>" + utilPct + "%</b> of rounds; " +
      "Operator runs through <b>" + holder + "</b> in <b>" + opBuy + "%</b> of rounds.";

    document.getElementById("evidenceChips").innerHTML =
      chip(seriesN, "series") + chip(mapsN, "maps") + chip(p.patchWindow, "patch window") +
      chip("Valid only", "sessions") + chip(p.modules.length, "modules");

    var html = "";

    if (has(p.modules, "meta")) {
      var rows = MAPS.slice(0, 7).map(function (mp) {
        var played = 2 + Math.floor(rnd() * 14);
        var win = Math.round(28 + rnd() * 48);
        return "<tr><td>" + cap(mp) + "</td><td>" + played + "</td><td>" + win + "%</td><td>" +
          (44 + Math.floor(rnd() * 16)) + "%</td><td>" + (44 + Math.floor(rnd() * 16)) + "%</td></tr>";
      }).join("");
      html += '<div class="report-section"><h3>01 · Map pool <span class="accent">&amp; side splits</span></h3>' +
        '<table class="data"><thead><tr><th>Map</th><th>Played</th><th>Win %</th><th>Atk rounds</th><th>Def rounds</th></tr></thead><tbody>' +
        rows + "</tbody></table></div>";
    }

    if (has(p.modules, "comps")) {
      var compRows = "";
      for (var i = 0; i < 3; i++) {
        var picks = [];
        for (var j = 0; j < 5; j++) picks.push(AGENTS[Math.floor(rnd() * AGENTS.length)]);
        compRows += "<tr><td>Comp " + (i + 1) + "</td><td>" + picks.join(" · ") + "</td><td>" +
          Math.round(12 + rnd() * 30) + "% of maps</td></tr>";
      }
      var pool = PLAYERS.slice(0, 5).map(function (pl) {
        return barRow(pl, Math.round(35 + rnd() * 60), AGENTS[Math.floor(rnd() * 6)]);
      }).join("");
      html += '<div class="report-section"><h3>02 · Pools <span class="accent">&amp; compositions</span></h3>' +
        '<table class="data"><thead><tr><th>Comp</th><th>Agents</th><th>Frequency</th></tr></thead><tbody>' + compRows + "</tbody></table>" +
        '<p style="color:var(--muted);font-size:13px;margin:14px 0 6px">Most-played agent per player (demo):</p>' + pool + "</div>";
    }

    if (has(p.modules, "utility")) {
      html += '<div class="report-section"><h3>03 · Utility <span class="accent">tendencies</span><span class="flag">Engine: Utility Placement</span></h3>' +
        '<p style="line-height:1.6">Top placeable zone repeats in <b>' + utilPct + "%</b> of analysed defence rounds. " +
        "Full heatmaps, per-ability filters and drill-downs live in the <b>Utility Placement &amp; Ability Analysis Engine</b> — " +
        "this report embeds the headline + evidence.</p></div>";
    }

    if (has(p.modules, "operator")) {
      html += '<div class="report-section"><h3>04 · Operator <span class="accent">profile</span><span class="flag">Engine: Sniper Profiler</span></h3>' +
        "<p style='line-height:1.6'>Buy rate <b>" + opBuy + "%</b> of rounds, primary holder <b>" + holder + "</b>. " +
        "Opening-setup zones by round-time bucket live in the <b>Operator Tendency &amp; Sniper Profiler</b>.</p></div>";
    }

    if (has(p.modules, "economy")) {
      html += '<div class="report-section"><h3>05 · Economy <span class="accent">&amp; round outcomes</span></h3>' +
        barRow("Full-buy round win %", Math.round(48 + rnd() * 22)) +
        barRow("Force-buy frequency", Math.round(14 + rnd() * 22)) +
        barRow("After-loss re-buy discipline", Math.round(45 + rnd() * 35)) + "</div>";
    }

    if (has(p.modules, "selfscout") && p.compare !== "No comparison") {
      html += '<div class="report-section"><h3>06 · Self-scout diff <span class="accent">vs ' + p.compare.split(" (")[0] + '</span></h3>' +
        '<p style="line-height:1.6">Flagged: our most-repeated setup zone overlaps ' + p.team + "'s default path on their strongest map. " +
        "Review the Utility Engine self-scout toggle (Cloud9 team_id 79 / Cloud9 GC 3429) before setting the veto.</p>" +
        '<div class="antistrat"><h4>⚔ Pre-match talking points</h4><p>' +
        "1) Ban/prefer their weakest side-split map. 2) Default pressure away from their anchored trap zone, then double-entry. " +
        "3) Trade the Operator holder early; play numbers after a won duel. (Coach-editable — backend templates per tendency.)</p></div></div>";
    }

    document.getElementById("reportBody").innerHTML =
      html || "<p style='color:var(--muted)'>No modules selected.</p>";

    var res = document.getElementById("results");
    res.classList.add("show");
    res.scrollIntoView({ behavior: "smooth", block: "start" });
  }
})();
