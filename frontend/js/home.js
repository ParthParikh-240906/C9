/* Home page: compulsory data-folder gate (Choose Folder picker + manual fallback)
   and tool-card locking. Unlocks on manual path OR native folder pick. */
(function () {
  "use strict";
  var cards = ["cardUtility", "cardOperator", "cardScout"]
    .map(function (id) { return document.getElementById(id); })
    .filter(Boolean);

  function showLinkedBox(label) {
    var box = document.getElementById("linkedBox");
    var out = document.getElementById("linkedPathOut");
    if (box) box.classList.add("show");
    if (out) out.textContent = label || C9.linkedLabel();
  }

  function setLocked(locked) {
    cards.forEach(function (c) {
      c.classList.toggle("locked", locked);
      var badge = c.querySelector("[data-lock]");
      if (badge) badge.style.display = locked ? "" : "none";
      if (locked) { c.setAttribute("aria-disabled", "true"); } else { c.removeAttribute("aria-disabled"); }
      if (!locked) {
        var base = c.getAttribute("href").split("?")[0];
        var p = C9.getDataPath();
        var f = C9.getFolderPick();
        c.href = base + (p ? "?data=" + encodeURIComponent(p) : f && f.name ? "?folder=" + encodeURIComponent(f.name) : "");
      }
    });
    var s1 = document.getElementById("step1");
    if (s1) s1.classList.toggle("done", !locked);
  }

  var wired = C9.wireDataForm({
    input: "dataPathInput",
    button: "linkDataBtn",
    msg: "dataMsg",
    linkedBox: "linkedBox",
    pathOut: "linkedPathOut",
    onLinked: function () { setLocked(false); },
  });

  // Native folder picker (shared.js announces via this event)
  window.addEventListener("c9-linked", function (e) {
    setLocked(false);
    showLinkedBox(e.detail && e.detail.label);
  });

  if (C9.isLinked()) { setLocked(false); showLinkedBox(C9.linkedLabel()); C9.refreshStatusPill(true); }
  else { setLocked(true); }

  cards.forEach(function (c) {
    c.addEventListener("click", function (e) {
      if (c.classList.contains("locked")) {
        e.preventDefault();
        var panel = document.getElementById("dataPanel");
        panel.scrollIntoView({ behavior: "smooth", block: "center" });
        var btn = document.querySelector("[data-choose-folder]");
        if (btn) { btn.classList.remove("shake"); void btn.offsetWidth; btn.classList.add("shake"); }
        if (wired) wired.showMsg("err", "Choose your data folder first (Step 1) — click “Choose Data Folder” and select your GRID data clone. All tools read from that folder on your system.");
        setTimeout(function () { if (btn) btn.focus({ preventScroll: true }); }, 450);
      }
    });
  });

  var changeBtn = document.getElementById("changePathBtn");
  if (changeBtn) {
    changeBtn.addEventListener("click", function () {
      C9.clearDataPath();
      C9.refreshStatusPill(false);
      setLocked(true);
      document.getElementById("linkedBox").classList.remove("show");
      var inp = document.getElementById("dataPathInput");
      if (inp) inp.value = "";
      var msg = document.getElementById("dataMsg");
      msg.className = "msg"; msg.textContent = "";
    });
  }
})();
