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
    btn.disabled = true;
    C9.callBackend("/api/operator", payload).then(function (resp) {
      C9.runProgress(btn, document.getElementById("progress"), function () {
        renderDemo(payload, !resp);
      });
    });
  });

  function renderDemo(p, isDemo) {
    var weaponName = p.weapon === "odin" ? "Odin" : "Operator";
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
