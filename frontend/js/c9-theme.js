/* Cloud9 theme layer — wallpaper, drifting clouds, spark particles, intro splash,
   scroll-reveal, card tilt, number counters. Pure visuals: no data/logic dependencies. */
(function () {
  "use strict";
  var doc = document, root = doc.documentElement;
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  var base = (function () { var s = doc.currentScript; return s ? s.src.replace(/js\/c9-theme\.js.*$/, "") : ""; })();

  function el(tag, cls, html) { var e = doc.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; }

  /* ---- wallpaper + drifting clouds ---- */
  function buildSky() {
    var sky = el("div", "sky-bg", '<div class="wall"></div><div class="drift d1"></div><div class="drift d2"></div><div class="drift d3"></div>');
    doc.body.insertBefore(sky, doc.body.firstChild);
    var glow = el("div", "cursor-glow");
    doc.body.appendChild(glow);
    window.addEventListener("pointermove", function (e) {
      glow.style.opacity = 1;
      glow.style.transform = "translate(" + e.clientX + "px," + e.clientY + "px)";
    }, { passive: true });
  }

  /* ---- rising blue sparks ---- */
  function buildSparks() {
    if (reduce) return;
    var cv = el("canvas"); cv.id = "c9-sparks"; doc.body.insertBefore(cv, doc.body.firstChild.nextSibling);
    var ctx = cv.getContext("2d"), W = 0, H = 0, dpr = Math.min(window.devicePixelRatio || 1, 2), P = [];
    function resize() {
      W = cv.clientWidth; H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function spawn(initial) {
      return {
        x: Math.random() * W, y: initial ? Math.random() * H : H + 10,
        r: 0.6 + Math.random() * 2.2, v: 0.15 + Math.random() * 0.55, a: 0.15 + Math.random() * 0.5,
        w: Math.random() * Math.PI * 2, white: Math.random() < 0.25,
      };
    }
    resize(); window.addEventListener("resize", resize);
    var n = Math.round(Math.min(90, Math.max(30, W / 22)));
    for (var i = 0; i < n; i++) P.push(spawn(true));
    var running = true;
    doc.addEventListener("visibilitychange", function () { running = !doc.hidden; if (running) frame(); });
    function frame() {
      if (!running) return;
      ctx.clearRect(0, 0, W, H);
      for (var i = 0; i < P.length; i++) {
        var p = P[i];
        p.y -= p.v; p.w += 0.012; p.x += Math.sin(p.w) * 0.25;
        if (p.y < -10) P[i] = spawn(false);
        var fade = Math.min(1, p.y / (H * 0.35));
        ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 6.283);
        ctx.fillStyle = (p.white ? "rgba(255,255,255," : "rgba(0,174,239,") + (p.a * Math.max(0.1, fade)).toFixed(3) + ")";
        ctx.shadowColor = "rgba(0,174,239,.9)"; ctx.shadowBlur = 8; ctx.fill();
      }
      requestAnimationFrame(frame);
    }
    frame();
  }

  /* ---- intro splash, once per browser session ---- */
  function splash() {
    if (reduce) return;
    try { if (sessionStorage.getItem("c9_splash")) return; sessionStorage.setItem("c9_splash", "1"); } catch (_) {}
    var s = el("div", "c9-splash",
      '<img src="' + base + 'assets/c9-logo.png?v=2" alt="Cloud9">' +
      "<b>Cloud9</b><em>Tactical Scouting · Sky's The Limit</em>");
    doc.body.appendChild(s);
    setTimeout(function () { if (s.parentNode) s.parentNode.removeChild(s); }, 2800);
  }

  /* ---- scroll reveal ---- */
  function reveal() {
    if (!("IntersectionObserver" in window) || reduce) return;
    var sel = ".page-head,.panel:not(.results),.step,.tool-card,footer,.hero-stats,.ticker";
    var nodes = doc.querySelectorAll(sel);
    root.classList.add("js-reveal");
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { threshold: 0.08 });
    Array.prototype.forEach.call(nodes, function (n, i) {
      n.classList.add("reveal");
      n.style.setProperty("--d", ((i % 4) * 0.09).toFixed(2) + "s");
      io.observe(n);
    });
    // safety net: never leave content hidden
    setTimeout(function () { Array.prototype.forEach.call(doc.querySelectorAll(".reveal:not(.in)"), function (n) { n.classList.add("in"); }); }, 2500);
  }

  /* ---- 3D tilt on tool cards ---- */
  function tilt() {
    if (reduce) return;
    Array.prototype.forEach.call(doc.querySelectorAll(".tool-card"), function (c) {
      c.addEventListener("pointermove", function (e) {
        if (c.classList.contains("locked")) return;
        var r = c.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        c.style.transform = "perspective(800px) rotateY(" + (x * 9).toFixed(2) + "deg) rotateX(" + (-y * 9).toFixed(2) + "deg) translateY(-5px)";
      });
      c.addEventListener("pointerleave", function () { c.style.transform = ""; });
    });
  }

  /* ---- animated counters: <b data-count="13" data-suffix="+">0</b> ---- */
  function counters() {
    var nodes = doc.querySelectorAll("[data-count]");
    Array.prototype.forEach.call(nodes, function (n) {
      var target = parseFloat(n.getAttribute("data-count")), suf = n.getAttribute("data-suffix") || "", pad = parseInt(n.getAttribute("data-pad") || "0", 10);
      function fmt(v) { var s = String(Math.round(v)); while (s.length < pad) s = "0" + s; return s + suf; }
      if (reduce) { n.textContent = fmt(target); return; }
      var t0 = null;
      function step(t) {
        if (t0 === null) t0 = t;
        var k = Math.min(1, (t - t0) / 1400), e = 1 - Math.pow(1 - k, 3);
        n.textContent = fmt(target * e);
        if (k < 1) requestAnimationFrame(step);
      }
      setTimeout(function () { requestAnimationFrame(step); }, 600);
    });
  }

  function init() { buildSky(); buildSparks(); splash(); reveal(); tilt(); counters(); }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", init); else init();
})();
