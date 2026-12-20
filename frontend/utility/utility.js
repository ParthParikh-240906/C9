/* Utility Placement & Ability Analysis Engine — PLACEABLE ONLY.
   Real backend: POST /api/utility (Python). Demo results clearly badged until then.
   Result view: calibrated 1:1 minimap + smooth density heat + A/B/C site labels +
   vector SVG tactical utility shapes (2-logo Trapwire lines, single-line Toxic Screen,
   Vyse Shear walls, directional cones/zones, true-scale radius rings) + setup pins/cards.
   The in-result ability chips filter ONLY the tactical utility layer; headline stats
   and setup cards stay as analysed. */
(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";

  var PLACEABLES = [
    ["trapwire", "Trapwire"], ["spycam", "Spycam"], ["cyber-cage", "Cyber Cage"],
    ["alarmbot", "Alarmbot"], ["turret", "Turret"], ["trademark", "Trademark"],
    ["shear", "Shear"], ["toxic-screen", "Toxic Screen"], ["sonic-sensor", "Sonic Sensor"],
  ];
  var LABEL = {};
  PLACEABLES.forEach(function (p) { LABEL[p[0]] = p[1]; });
  function label(id) { return LABEL[id] || id; }

  var ABILITY_COLOR = {
    "trapwire": "#38e8ff",
    "toxic-screen": "#22e58a",
    "shear": "#c084fc",
    "turret": "#ffb703",
    "spycam": "#38bdf8",
    "sonic-sensor": "#7dd3fc",
    "alarmbot": "#fbbf24",
    "trademark": "#f59e0b",
    "cyber-cage": "#67e8f9",
  };
  function colorFor(ab) { return ABILITY_COLOR[ab] || "#ff4655"; }

  var mapsMetaPromise = null;
  function loadMapsMeta() {
    if (!mapsMetaPromise) {
      mapsMetaPromise = fetch("../assets/maps/maps.json")
        .then(function (r) { return r.ok ? r.json() : {}; })
        .catch(function () { return {}; });
    }
    return mapsMetaPromise;
  }

  var fAbility = document.getElementById("fAbility");
  fAbility.innerHTML = '<option value="">All placeable abilities</option>' + PLACEABLES.map(function (p) {
    return '<option value="' + p[0] + '">' + p[1] + " (" + p[0] + ")</option>";
  }).join("");
  document.getElementById("fMinRounds").addEventListener("input", function (e) {
    document.getElementById("minRoundsVal").textContent = e.target.value;
  });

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
  function chip(v, labelText) { return '<span class="chip"><b>' + v + "</b> " + labelText + "</span>"; }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function svgEl(tag, attrs) {
    var e = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (attrs[k] != null) e.setAttribute(k, String(attrs[k]));
      });
    }
    return e;
  }
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function fmtWhen(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return iso || "";
    function pad(n) { return (n < 10 ? "0" : "") + n; }
    return d.getUTCDate() + " " + MONTHS[d.getUTCMonth()] + " " + d.getUTCFullYear() +
      ", " + pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()) + " UTC";
  }
  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }

  document.getElementById("runBtn").addEventListener("click", function () {
    showFilterMsg("");
    if (!C9.isLinked()) { C9.enforceGate(); return; }
    if (!C9.validateRequired(["fTeam", "fMap", "fSide"])) {
      showFilterMsg("Please select the required filters: opponent team, map and side.");
      return;
    }
    var payload = {
      dataPath: C9.getDataPath(), dataFolder: C9.getFolderPick(), tool: "utility",
      team: val("fTeam"), map: val("fMap"), side: val("fSide"),
      agent: val("fAgent") || "all", abilityClass: "placeable", ability: val("fAbility") || "all",
      player: val("fPlayer") || "all", patch: val("fPatch") || "all", event: val("fEvent") || "all",
      range: val("fRange"), minRounds: +document.getElementById("fMinRounds").value,
      qualityOkOnly: document.getElementById("fQualityOk").checked,
    };
    var btn = this;
    var begun = C9.beginProgress(btn, document.getElementById("progress"));
    C9.callBackend("/api/utility", payload).then(function (resp) {
      begun.finish(function () {
        if (resp && resp.ok && resp.grid) renderReal(payload, resp);
        else renderDemo(payload, true);
      });
    }).catch(function () {
      begun.finish(function () { renderDemo(payload, true); });
    });
  });

  /* ---------- SVG tactical utility shape builders ---------- */
  function addIconBadge(parent, x, y, r, ability, strokeCol, selected) {
    if (selected) {
      parent.appendChild(svgEl("circle", {
        cx: x, cy: y, r: r + 4.5, fill: "none",
        stroke: "#ffffff", "stroke-width": 2, opacity: 0.9,
      }));
    }
    parent.appendChild(svgEl("circle", {
      cx: x, cy: y, r: r, fill: "#0b141d", "fill-opacity": 0.92,
      stroke: strokeCol, "stroke-width": selected ? 2.8 : 2.1,
    }));
    var sz = r * 1.44;
    var im = svgEl("image", {
      href: "../assets/abilities/" + ability + ".png",
      x: x - sz / 2, y: y - sz / 2, width: sz, height: sz,
      preserveAspectRatio: "xMidYMid meet",
    });
    parent.appendChild(im);
  }

  function addConePath(parent, x, y, du, dv, coneDeg, rangeSvg, col, selected, isRaw) {
    var baseAng = Math.atan2(dv, du);
    var half = (coneDeg * Math.PI / 180) / 2;
    var a1 = baseAng - half, a2 = baseAng + half;
    var x1 = x + Math.cos(a1) * rangeSvg, y1 = y + Math.sin(a1) * rangeSvg;
    var x2 = x + Math.cos(a2) * rangeSvg, y2 = y + Math.sin(a2) * rangeSvg;
    var largeArc = coneDeg > 180 ? 1 : 0;
    var d = "M " + x.toFixed(1) + " " + y.toFixed(1) +
      " L " + x1.toFixed(1) + " " + y1.toFixed(1) +
      " A " + rangeSvg.toFixed(1) + " " + rangeSvg.toFixed(1) + " 0 " + largeArc + " 1 " +
      x2.toFixed(1) + " " + y2.toFixed(1) + " Z";
    parent.appendChild(svgEl("path", {
      d: d, fill: col, "fill-opacity": selected ? 0.28 : (isRaw ? 0.11 : 0.18),
      stroke: col, "stroke-width": selected ? 2 : 1.4, "stroke-opacity": selected ? 0.85 : 0.55,
      "stroke-dasharray": "5 4",
    }));
  }

  function buildShapeGroup(ability, shape, opts) {
    // opts: { selected, dim, isRaw, onClick, onEnter, onMove, onLeave }
    var g = svgEl("g", {
      class: "util-item" + (opts.isRaw ? " raw-item" : "") +
        (opts.selected ? " is-selected" : "") + (opts.dim ? " is-dim" : ""),
    });
    var col = colorFor(ability);
    var kind = (shape && shape.kind) || "point";
    var baseR = opts.isRaw ? 10 : (opts.selected ? 16 : 14);

    if (kind === "tripwire") {
      var x1 = shape.u1 * 1000, y1 = shape.v1 * 1000;
      var x2 = shape.u2 * 1000, y2 = shape.v2 * 1000;
      var dist = Math.hypot(x2 - x1, y2 - y1);
      // Wide invisible hit-target line so hovering anywhere on the wire feels responsive
      g.appendChild(svgEl("line", {
        x1: x1, y1: y1, x2: x2, y2: y2,
        stroke: "transparent", "stroke-width": 16,
      }));
      // Outer electric cyan glow
      g.appendChild(svgEl("line", {
        x1: x1, y1: y1, x2: x2, y2: y2,
        stroke: col, "stroke-width": opts.selected ? 10 : 7,
        "stroke-opacity": opts.selected ? 0.36 : 0.22, "stroke-linecap": "round",
      }));
      // Crisp wire core + laser pulse highlight
      g.appendChild(svgEl("line", {
        x1: x1, y1: y1, x2: x2, y2: y2,
        stroke: col, "stroke-width": opts.selected ? 3.4 : 2.6, "stroke-linecap": "round",
      }));
      g.appendChild(svgEl("line", {
        x1: x1, y1: y1, x2: x2, y2: y2,
        stroke: "#ffffff", "stroke-width": 1.1, "stroke-opacity": 0.85,
        "stroke-dasharray": "5 4",
      }));
      // Two Cypher Trapwire logos anchored at opposite wall endpoints
      var endR = opts.isRaw ? clamp(dist * 0.38, 7.5, 10) : clamp(dist * 0.42, 9.5, baseR);
      addIconBadge(g, x1, y1, endR, ability, col, opts.selected);
      addIconBadge(g, x2, y2, endR, ability, col, opts.selected);
    } else if (kind === "toxic-screen") {
      var segs = (shape.segments && shape.segments.length)
        ? shape.segments : [[shape.u1, shape.v1, shape.u2, shape.v2]];
      var prevEnd = null;
      segs.forEach(function (seg, si) {
        var sx1 = seg[0] * 1000, sy1 = seg[1] * 1000;
        var sx2 = seg[2] * 1000, sy2 = seg[3] * 1000;
        var slen = Math.hypot(sx2 - sx1, sy2 - sy1) || 1;
        var sdx = (sx2 - sx1) / slen, sdy = (sy2 - sy1) / slen;
        if (prevEnd) {
          // Teleporter jump: dashed connector between portal entry and exit segments
          g.appendChild(svgEl("line", {
            x1: prevEnd[0], y1: prevEnd[1], x2: sx1, y2: sy1,
            stroke: "#9fb3c8", "stroke-width": 2, "stroke-dasharray": "5 5", "stroke-opacity": 0.75,
          }));
          [prevEnd, [sx1, sy1]].forEach(function (pt) {
            g.appendChild(svgEl("circle", {
              cx: pt[0], cy: pt[1], r: 4, fill: "#0b141d", stroke: "#9fb3c8", "stroke-width": 1.6,
            }));
          });
        }
        g.appendChild(svgEl("line", {
          x1: sx1, y1: sy1, x2: sx2, y2: sy2,
          stroke: "transparent", "stroke-width": 18,
        }));
        g.appendChild(svgEl("line", {
          x1: sx1, y1: sy1, x2: sx2, y2: sy2,
          stroke: col, "stroke-width": opts.selected ? 15 : 11,
          "stroke-opacity": opts.selected ? 0.32 : 0.2, "stroke-linecap": "round",
        }));
        g.appendChild(svgEl("line", {
          x1: sx1, y1: sy1, x2: sx2, y2: sy2,
          stroke: col, "stroke-width": opts.selected ? 5.2 : 4,
          "stroke-opacity": 0.94, "stroke-linecap": "round",
        }));
        g.appendChild(svgEl("line", {
          x1: sx1, y1: sy1, x2: sx2, y2: sy2,
          stroke: "#c8ffe2", "stroke-width": 1.4, "stroke-opacity": 0.9,
        }));
        if (!opts.isRaw) {
          var step = 38;
          for (var d = step; d < slen - 14; d += step) {
            g.appendChild(svgEl("circle", {
              cx: sx1 + sdx * d, cy: sy1 + sdy * d, r: 2.5,
              fill: "#0b141d", stroke: "#c8ffe2", "stroke-width": 1.2,
            }));
          }
        }
        if (si === segs.length - 1) {
          var ax = sx2 - sdx * 10, ay = sy2 - sdy * 10;
          var px = -sdy * 6, py = sdx * 6;
          g.appendChild(svgEl("polyline", {
            points: (ax + px).toFixed(1) + "," + (ay + py).toFixed(1) + " " +
              sx2.toFixed(1) + "," + sy2.toFixed(1) + " " +
              (ax - px).toFixed(1) + "," + (ay - py).toFixed(1),
            fill: "none", stroke: "#c8ffe2", "stroke-width": 2,
            "stroke-linecap": "round", "stroke-linejoin": "round",
          }));
        }
        if (si === 0) addIconBadge(g, sx1, sy1, baseR, ability, col, opts.selected);
        prevEnd = [sx2, sy2];
      });
    } else if (kind === "wall-trap") {
      // Vyse Shear: metallic violet wall-to-wall barrier + center Shear logo
      var wx1 = shape.u1 * 1000, wy1 = shape.v1 * 1000;
      var wx2 = shape.u2 * 1000, wy2 = shape.v2 * 1000;
      var wlen = Math.hypot(wx2 - wx1, wy2 - wy1) || 1;
      var wnx = -(wy2 - wy1) / wlen, wny = (wx2 - wx1) / wlen;
      g.appendChild(svgEl("line", {
        x1: wx1, y1: wy1, x2: wx2, y2: wy2,
        stroke: "transparent", "stroke-width": 16,
      }));
      g.appendChild(svgEl("line", {
        x1: wx1, y1: wy1, x2: wx2, y2: wy2,
        stroke: col, "stroke-width": opts.selected ? 11 : 8,
        "stroke-opacity": opts.selected ? 0.34 : 0.2, "stroke-linecap": "round",
      }));
      g.appendChild(svgEl("line", {
        x1: wx1, y1: wy1, x2: wx2, y2: wy2,
        stroke: col, "stroke-width": opts.selected ? 4.4 : 3.4, "stroke-linecap": "round",
      }));
      // Metallic wall-mount end brackets
      var cap = 6;
      g.appendChild(svgEl("line", {
        x1: wx1 - wnx * cap, y1: wy1 - wny * cap, x2: wx1 + wnx * cap, y2: wy1 + wny * cap,
        stroke: "#f3e8ff", "stroke-width": 2.2, "stroke-linecap": "round",
      }));
      g.appendChild(svgEl("line", {
        x1: wx2 - wnx * cap, y1: wy2 - wny * cap, x2: wx2 + wnx * cap, y2: wy2 + wny * cap,
        stroke: "#f3e8ff", "stroke-width": 2.2, "stroke-linecap": "round",
      }));
      addIconBadge(g, (wx1 + wx2) / 2, (wy1 + wy2) / 2, baseR, ability, col, opts.selected);
    } else if (kind === "cone" || kind === "wall-cone") {
      // Killjoy Turret (100°) / Cypher Spycam (95°)
      var cx = shape.u * 1000, cy = shape.v * 1000;
      var rangeSvg = (shape.rangeUv || 0.075) * 1000;
      addConePath(g, cx, cy, shape.du || 0, shape.dv || -1, shape.coneDeg || 95,
        rangeSvg, col, opts.selected, opts.isRaw);
      addIconBadge(g, cx, cy, baseR, ability, col, opts.selected);
    } else if (kind === "wall-zone") {
      // Deadlock Sonic Sensor: rectangular sound-detection zone projecting into choke
      var zx = shape.u * 1000, zy = shape.v * 1000;
      var zdx = shape.du || 0, zdy = shape.dv || -1;
      var zlen = (shape.lengthUv || 0.055) * 1000;
      var zhw = ((shape.widthUv || 0.028) * 1000) / 2;
      var pnx = -zdy, pny = zdx;
      var p1x = zx + pnx * zhw, p1y = zy + pny * zhw;
      var p2x = p1x + zdx * zlen, p2y = p1y + zdy * zlen;
      var p3x = zx - pnx * zhw + zdx * zlen, p3y = zy - pny * zhw + zdy * zlen;
      var p4x = zx - pnx * zhw, p4y = zy - pny * zhw;
      g.appendChild(svgEl("polygon", {
        points: p1x.toFixed(1) + "," + p1y.toFixed(1) + " " +
          p2x.toFixed(1) + "," + p2y.toFixed(1) + " " +
          p3x.toFixed(1) + "," + p3y.toFixed(1) + " " +
          p4x.toFixed(1) + "," + p4y.toFixed(1),
        fill: col, "fill-opacity": opts.selected ? 0.28 : (opts.isRaw ? 0.12 : 0.18),
        stroke: col, "stroke-width": opts.selected ? 2 : 1.4, "stroke-dasharray": "5 3",
      }));
      // Subtle acoustic wave ticks inside zone
      if (!opts.isRaw) {
        [0.35, 0.68].forEach(function (frac) {
          var wx = zx + zdx * zlen * frac, wy = zy + zdy * zlen * frac;
          g.appendChild(svgEl("line", {
            x1: wx - pnx * zhw * 0.65, y1: wy - pny * zhw * 0.65,
            x2: wx + pnx * zhw * 0.65, y2: wy + pny * zhw * 0.65,
            stroke: col, "stroke-width": 1.3, "stroke-opacity": 0.6,
          }));
        });
      }
      addIconBadge(g, zx, zy, baseR, ability, col, opts.selected);
    } else if (kind === "radius") {
      // Alarmbot (7 m) / Trademark (10 m) / Cyber Cage (4.5 m)
      var rx = shape.u * 1000, ry = shape.v * 1000;
      var rad = (shape.radiusUv || 0.04) * 1000;
      var isCage = ability === "cyber-cage";
      g.appendChild(svgEl("circle", {
        cx: rx, cy: ry, r: rad,
        fill: col,
        "fill-opacity": opts.selected ? (isCage ? 0.24 : 0.14) : (opts.isRaw ? 0.04 : (isCage ? 0.12 : 0.07)),
        stroke: col, "stroke-width": opts.selected ? 2.1 : 1.4,
        "stroke-opacity": opts.selected ? 0.85 : (opts.isRaw ? 0.35 : 0.55),
        "stroke-dasharray": isCage ? "none" : "6 4",
      }));
      addIconBadge(g, rx, ry, baseR, ability, col, opts.selected);
    } else {
      var px0 = (shape ? shape.u : 0.5) * 1000, py0 = (shape ? shape.v : 0.5) * 1000;
      addIconBadge(g, px0, py0, baseR, ability, col, opts.selected);
    }

    if (opts.onClick) g.addEventListener("click", opts.onClick);
    if (opts.onEnter) g.addEventListener("mouseenter", opts.onEnter);
    if (opts.onMove) g.addEventListener("mousemove", opts.onMove);
    if (opts.onLeave) g.addEventListener("mouseleave", opts.onLeave);
    return g;
  }

  function placeSetupPinCoords(s, occupiedBoxes) {
    var ax = s.cx * 1000, ay = s.cy * 1000;
    var sh = s.shape;
    var txt = "#" + s.rank + " · " + Math.round(s.pct) + "%";
    var w = Math.max(54, txt.length * 7.2 + 12);
    var h = 21;
    var candidates = [];

    if (sh && (sh.kind === "tripwire" || sh.kind === "wall-trap" || sh.kind === "toxic-screen") &&
        sh.u1 != null && sh.u2 != null) {
      var lx = (sh.u2 - sh.u1) * 1000, ly = (sh.v2 - sh.v1) * 1000;
      var lmag = Math.hypot(lx, ly) || 1;
      var pnx = -ly / lmag, pny = lx / lmag;
      if (pny > 0.25) { pnx = -pnx; pny = -pny; }
      if (sh.kind === "toxic-screen") {
        ax = (sh.u1 + (sh.u2 - sh.u1) * 0.24) * 1000;
        ay = (sh.v1 + (sh.v2 - sh.v1) * 0.24) * 1000;
      }
      var d0 = sh.kind === "tripwire" ? 36 : 32;
      candidates.push([pnx * d0, pny * d0]);
      candidates.push([-pnx * d0, -pny * d0]);
      candidates.push([pnx * (d0 + 24), pny * (d0 + 24)]);
      candidates.push([-pnx * (d0 + 24), -pny * (d0 + 24)]);
    }
    // Additional ring of fallback offsets around anchor
    var rings = [
      [34, -30], [-34, -30], [34, 30], [-34, 30],
      [0, -38], [0, 38], [58, -12], [-58, -12],
      [58, 16], [-58, 16], [42, -52], [-42, -52],
      [42, 52], [-42, 52], [82, -30], [-82, -30],
    ];
    rings.forEach(function (r) { candidates.push(r); });

    function collides(cx, cy) {
      var x1 = cx - w / 2 - 3, y1 = cy - h / 2 - 3;
      var x2 = cx + w / 2 + 3, y2 = cy + h / 2 + 3;
      for (var i = 0; i < occupiedBoxes.length; i++) {
        var b = occupiedBoxes[i];
        if (!(x2 < b[0] || x1 > b[2] || y2 < b[1] || y1 > b[3])) return true;
      }
      return false;
    }

    var bestX = clamp(ax + candidates[0][0], w / 2 + 8, 992 - w / 2);
    var bestY = clamp(ay + candidates[0][1], h / 2 + 8, 992 - h / 2);
    for (var c = 0; c < candidates.length; c++) {
      var cx = clamp(ax + candidates[c][0], w / 2 + 8, 992 - w / 2);
      var cy = clamp(ay + candidates[c][1], h / 2 + 8, 992 - h / 2);
      if (!collides(cx, cy)) {
        bestX = cx;
        bestY = cy;
        break;
      }
    }
    occupiedBoxes.push([bestX - w / 2, bestY - h / 2, bestX + w / 2, bestY + h / 2]);
    return { ax: ax, ay: ay, x: bestX, y: bestY, w: w, h: h, txt: txt };
  }

  function addSetupPin(parent, s, selected, handlers, pos) {
    var g = svgEl("g", { class: "setup-pin-g" });
    g.appendChild(svgEl("line", {
      x1: pos.ax, y1: pos.ay, x2: pos.x, y2: pos.y,
      stroke: selected ? "#ff4655" : "rgba(236,232,225,.5)", "stroke-width": 1.3,
    }));
    g.appendChild(svgEl("rect", {
      x: pos.x - pos.w / 2, y: pos.y - pos.h / 2, width: pos.w, height: pos.h, rx: 4,
      fill: selected ? "#ff4655" : "rgba(11,20,29,.92)",
      stroke: selected ? "#ffffff" : colorFor(s.ability),
      "stroke-width": selected ? 2 : 1.4,
    }));
    var t = svgEl("text", {
      x: pos.x, y: pos.y + 4.5, "text-anchor": "middle",
      fill: "#ffffff", "font-family": "'Barlow Condensed',sans-serif",
      "font-size": 13.5, "font-weight": 700, "letter-spacing": "0.6px",
    });
    t.textContent = pos.txt;
    g.appendChild(t);
    if (handlers.onClick) g.addEventListener("click", handlers.onClick);
    if (handlers.onEnter) g.addEventListener("mouseenter", handlers.onEnter);
    if (handlers.onMove) g.addEventListener("mousemove", handlers.onMove);
    if (handlers.onLeave) g.addEventListener("mouseleave", handlers.onLeave);
    return g;
  }

  function shapeMetricText(shape) {
    if (!shape) return "";
    if (shape.kind === "tripwire" && shape.lengthM) return shape.lengthM + " m wall-to-wall wire";
    if (shape.kind === "toxic-screen" && shape.lengthM) return shape.lengthM + " m emitter wall";
    if (shape.kind === "wall-trap" && shape.lengthM) return shape.lengthM + " m metal wall trap";
    if (shape.kind === "point") return "device placement (facing not in data)";
    if (shape.kind === "wall-zone" && shape.lengthM) return shape.lengthM + " m sound detection zone";
    if (shape.kind === "radius" && shape.radiusM) return shape.radiusM + " m radius";
    return "deployment zone";
  }

  /* ---------- shared map-stage renderer (real + demo) ---------- */
  var stageState = null;

  /* Map zoom/pan: scale+translate the inner layer (image, heat, shapes, labels
     all move together). Buttons + drag-to-pan when zoomed + Ctrl-wheel + dblclick. */
  var mapZoom = { scale: 1, x: 0, y: 0 };
  function applyMapZoom() {
    var inner = document.getElementById("mapZoomInner");
    var stage = document.getElementById("mapStage");
    if (!inner) return;
    inner.style.transform = "translate(" + mapZoom.x + "px," + mapZoom.y + "px) scale(" + mapZoom.scale + ")";
    if (stage) stage.style.cursor = mapZoom.scale > 1 ? "grab" : "";
    var lbl = document.getElementById("zoomLevel");
    if (lbl) lbl.textContent = Math.round(mapZoom.scale * 100) + "%";
  }
  function setMapZoom(s) {
    mapZoom.scale = Math.min(4, Math.max(1, s));
    if (mapZoom.scale === 1) { mapZoom.x = 0; mapZoom.y = 0; }
    applyMapZoom();
  }
  function resetMapZoom() { mapZoom.scale = 1; mapZoom.x = 0; mapZoom.y = 0; applyMapZoom(); }
  (function wireMapZoom() {
    var stage = document.getElementById("mapStage");
    if (!stage) return;
    var zin = document.getElementById("zoomInBtn"), zout = document.getElementById("zoomOutBtn"), zreset = document.getElementById("zoomResetBtn");
    if (zin) zin.addEventListener("click", function () { setMapZoom(mapZoom.scale * 1.3); });
    if (zout) zout.addEventListener("click", function () { setMapZoom(mapZoom.scale / 1.3); });
    if (zreset) zreset.addEventListener("click", resetMapZoom);
    stage.addEventListener("dblclick", function () { if (mapZoom.scale > 1) resetMapZoom(); else setMapZoom(2); });
    stage.addEventListener("wheel", function (e) {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      setMapZoom(mapZoom.scale * (e.deltaY < 0 ? 1.12 : 1 / 1.12));
    }, { passive: false });
    var drag = null;
    stage.addEventListener("pointerdown", function (e) {
      if (mapZoom.scale <= 1 || e.target.closest(".map-zoom-controls") || e.target.closest("button")) return;
      drag = { x: e.clientX, y: e.clientY, ox: mapZoom.x, oy: mapZoom.y };
      stage.setPointerCapture(e.pointerId);
      stage.style.cursor = "grabbing";
    });
    stage.addEventListener("pointermove", function (e) {
      if (!drag) return;
      mapZoom.x = drag.ox + (e.clientX - drag.x);
      mapZoom.y = drag.oy + (e.clientY - drag.y);
      applyMapZoom();
    });
    function endDrag() { drag = null; applyMapZoom(); }
    stage.addEventListener("pointerup", endDrag);
    stage.addEventListener("pointercancel", endDrag);
  })();

  function renderStage(opts) {
    // opts: {map, mapLabels, grid, setups, allSetups, points, defaultAbility}
    var stage = document.getElementById("mapStage");
    var canvas = document.getElementById("heatCanvas");
    var img = document.getElementById("mapBg");
    var siteLayer = document.getElementById("siteLabelLayer");
    var svg = document.getElementById("utilSvg");
    var tip = document.getElementById("mapTip");
    var chipsBox = document.getElementById("abilityChips");
    var note = document.getElementById("logoCountNote");

    var modeClustersBtn = document.getElementById("modeClustersBtn");
    var modeRawBtn = document.getElementById("modeRawBtn");
    var toggleHeatBtn = document.getElementById("toggleHeatBtn");
    var toggleLabelsBtn = document.getElementById("toggleLabelsBtn");

    var setups = opts.setups || [];
    var allSetups = opts.allSetups || setups;
    var matchesList = opts.matches || [];
    var matchFilter = null;   // gameId or null = all matches
    var agentFilter = null;   // agent slug or null = all agents present
    var points = opts.points || [];
    var mapLabels = opts.mapLabels || [];
    var selected = setups.length ? setups[0].id : null;
    var activeAbility = opts.defaultAbility || "all";
    var viewMode = setups.length ? "clusters" : "raw"; // default: Setup clusters first
    var showHeat = false; // density heat off by default; toggle in the map toolbar
    var showLabels = true;
    var imgOk = false;
    resetMapZoom();

    // Official Valorant-API minimaps are exact 1024x1024 squares (|xM| == |yM|).
    stage.style.aspectRatio = "1 / 1";
    img.onerror = function () { imgOk = false; drawHeat(); };
    img.onload = function () { imgOk = true; drawHeat(); };
    img.style.display = "";
    img.src = "../assets/maps/" + opts.map + ".png";

    function syncControlButtons() {
      modeClustersBtn.classList.toggle("active", viewMode === "clusters");
      modeRawBtn.classList.toggle("active", viewMode === "raw");
      toggleHeatBtn.classList.toggle("active", showHeat);
      toggleHeatBtn.setAttribute("aria-pressed", String(showHeat));
      toggleLabelsBtn.classList.toggle("active", showLabels);
      toggleLabelsBtn.setAttribute("aria-pressed", String(showLabels));
      siteLayer.style.display = showLabels ? "" : "none";
    }

    function renderSiteLabels(lbls) {
      siteLayer.innerHTML = "";
      (lbls || []).forEach(function (l) {
        var b = el("span", "site-badge " + (l.kind === "spawn" ? "spawn" : "site"), l.label);
        b.style.left = (l.u * 100) + "%";
        b.style.top = (l.v * 100) + "%";
        siteLayer.appendChild(b);
      });
    }
    if (mapLabels.length) {
      renderSiteLabels(mapLabels);
    } else {
      loadMapsMeta().then(function (meta) {
        var m = meta && meta[opts.map];
        if (m && m.labels) renderSiteLabels(m.labels);
      });
    }

    // Tooltip helpers
    function showTip(e, titleText, metaText) {
      tip.innerHTML = "";
      tip.appendChild(el("b", null, titleText));
      if (metaText) tip.appendChild(el("span", "tip-meta", metaText));
      tip.style.display = "block";
      positionTip(e);
    }
    function positionTip(e) {
      var r = stage.getBoundingClientRect();
      var mx = e.clientX - r.left, my = e.clientY - r.top;
      var tw = tip.offsetWidth || 200, th = tip.offsetHeight || 48;
      var left = (mx + 16 + tw > r.width) ? Math.max(8, mx - tw - 14) : (mx + 14);
      var top = (my + 14 + th > r.height) ? Math.max(8, my - th - 12) : (my + 12);
      tip.style.left = left + "px";
      tip.style.top = top + "px";
    }
    function hideTip() { tip.style.display = "none"; }

    // Ability counts for chips
    var counts = {};
    points.forEach(function (pt) { counts[pt.ability] = (counts[pt.ability] || 0) + 1; });
    var present = Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; });
    if (activeAbility !== "all" && present.indexOf(activeAbility) === -1) activeAbility = "all";

    function filteredPoints() {
      var pts = activeAbility === "all"
        ? points
        : points.filter(function (pt) { return pt.ability === activeAbility; });
      if (agentFilter) {
        pts = pts.filter(function (pt) { return pt.agent === agentFilter; });
      }
      if (matchFilter) {
        pts = pts.filter(function (pt) { return pt.gameId === matchFilter; });
      }
      return pts;
    }

    function visibleClusterSetups() {
      if (matchFilter || agentFilter) return []; // match/agent mode: raw shapes for that slice only
      if (activeAbility === "all") return setups;
      var inShown = setups.filter(function (s) { return s.ability === activeAbility; });
      if (inShown.length) return inShown;
      // Fall back to allSetups for that ability if minRounds hid smaller clusters
      return allSetups.filter(function (s) { return s.ability === activeAbility; });
    }

    function renderUtilities() {
      svg.innerHTML = "";
      hideTip();
      var shapesLayer = svgEl("g", { class: "shapes-layer" });
      var pinsLayer = svgEl("g", { class: "pins-layer" });
      svg.appendChild(shapesLayer);
      svg.appendChild(pinsLayer);

      if (viewMode === "clusters") {
        var list = visibleClusterSetups();
        if (list.length) {
          // On dense multi-ability maps (>12 clusters), cap visible text pills to the
          // selected setup + top 10 highest-frequency setups (all shapes remain clickable
          // and hoverable) and lay out pills in rank order with collision avoidance.
          var pinAllowed = {};
          var pinLimit = list.length > 12 ? 10 : list.length;
          var byRank = list.slice().sort(function (a, b) { return a.rank - b.rank; });
          byRank.slice(0, pinLimit).forEach(function (s) { pinAllowed[s.id] = true; });
          if (selected != null) pinAllowed[selected] = true;

          // Compute non-overlapping pin positions (selected first, then by rank)
          var pinOrder = byRank.filter(function (s) { return pinAllowed[s.id]; }).sort(function (a, b) {
            if (a.id === selected) return -1;
            if (b.id === selected) return 1;
            return a.rank - b.rank;
          });
          var occupied = [];
          var pinPosById = {};
          pinOrder.forEach(function (s) {
            pinPosById[s.id] = placeSetupPinCoords(s, occupied);
          });

          // Draw unselected shapes first, selected setup last so it sits cleanly on top
          var ordered = list.slice().sort(function (a, b) {
            return (a.id === selected ? 1 : 0) - (b.id === selected ? 1 : 0);
          });
          var anySelectedVisible = ordered.some(function (s) { return s.id === selected; });
          ordered.forEach(function (s) {
            var isSel = s.id === selected;
            var ab = s.ability || activeAbility || "trapwire";
            var sh = s.shape || { kind: "point", u: s.cx, v: s.cy };
            var who = (s.players || []).slice(0, 2).map(function (pl) { return pl.name; }).join(", ");
            var title = "Strategy #" + s.rank + " · " + label(ab) + (s.zoneName ? " (" + s.zoneName + ")" : "");
            var meta = Math.round(s.pct) + "% (" + s.roundsHit + "/" + s.roundsTotal + " rds · " +
              s.casts + " casts) · " + shapeMetricText(sh) + (who ? " · " + who : "");
            var handlers = {
              onClick: function () { selectSetup(s.id, true); },
              onEnter: function (e) { showTip(e, title, meta); },
              onMove: positionTip,
              onLeave: hideTip,
            };
            shapesLayer.appendChild(buildShapeGroup(ab, sh, {
              selected: isSel,
              dim: anySelectedVisible && !isSel && list.length > 1,
              isRaw: false,
              onClick: handlers.onClick,
              onEnter: handlers.onEnter,
              onMove: handlers.onMove,
              onLeave: handlers.onLeave,
            }));
            if (pinPosById[s.id]) {
              pinsLayer.appendChild(addSetupPin(pinsLayer, s, isSel, handlers, pinPosById[s.id]));
            }
          });
          var pinNote = list.length > pinLimit ? " (badges on top " + pinLimit + " — hover any shape)" : "";
          note.textContent = "Showing " + list.length + " ability strateg" + (list.length === 1 ? "y" : "ies") +
            (activeAbility !== "all" ? " · " + label(activeAbility) : " · all placeable") + pinNote;
          return;
        }
        // No repeated clusters for this slice: fall through gracefully to show raw casts
      }

      var pts = filteredPoints();
      var maxDraw = 360;
      var stride = Math.max(1, Math.ceil(pts.length / maxDraw));
      var shown = 0;
      for (var i = 0; i < pts.length; i += stride) {
        (function (pt) {
          var sh = pt.shape || { kind: "point", u: pt.u, v: pt.v };
          var isSel = selected != null && pt.setupId === selected;
          var title = label(pt.ability) + (pt.player ? " — " + pt.player : "");
          var meta = shapeMetricText(sh) +
            (pt.round ? " · Round " + pt.round : "") +
            (pt.seriesId ? " · series " + pt.seriesId : "");
          shapesLayer.appendChild(buildShapeGroup(pt.ability, sh, {
            selected: isSel,
            dim: false,
            isRaw: true,
            onClick: pt.setupId ? function () { selectSetup(pt.setupId, true); } : null,
            onEnter: function (e) { showTip(e, title, meta); },
            onMove: positionTip,
            onLeave: hideTip,
          }));
        })(pts[i]);
        shown++;
      }
      var fallbackSuffix = (viewMode === "clusters" && pts.length)
        ? " (no repeated 3+ cluster — showing individual casts)" : "";
      note.textContent = "Showing " + shown + " of " + pts.length + " deployments" +
        (activeAbility !== "all" ? " · " + label(activeAbility) : " · all placeable") +
        (pts.length > shown ? " (sampled for clarity)" : "") + fallbackSuffix;
    }

    function renderChips() {
      chipsBox.innerHTML = "";
      function mkChip(value, text, iconId, n) {
        var b = el("button", "abl-chip" + (activeAbility === value ? " active" : ""));
        b.type = "button";
        if (iconId) {
          var im = document.createElement("img");
          im.src = "../assets/abilities/" + iconId + ".png";
          im.alt = "";
          b.appendChild(im);
        }
        b.appendChild(document.createTextNode(text));
        var s = el("span", "n", String(n));
        b.appendChild(s);
        b.addEventListener("click", function () {
          activeAbility = value;
          renderChips();
          renderUtilities(); // only the tactical utility layer changes — stats/setups stay as analysed
        });
        return b;
      }
      chipsBox.appendChild(mkChip("all", "All utilities", null, points.length));
      present.forEach(function (a) { chipsBox.appendChild(mkChip(a, label(a), a, counts[a])); });
    }

    function mkFilterChip(box, active, labelText, n, onClick) {
      var b = el("button", "abl-chip" + (active ? " active" : ""));
      b.type = "button";
      b.appendChild(document.createTextNode(labelText));
      b.appendChild(el("span", "n", String(n)));
      b.addEventListener("click", onClick);
      box.appendChild(b);
    }

    function updateMatchInfo() {
      var info = document.getElementById("matchCompInfo");
      if (!info) return;
      if (!matchFilter) { info.style.display = "none"; info.textContent = ""; return; }
      var m = null;
      matchesList.forEach(function (x) { if (x.gameId === matchFilter) m = x; });
      if (!m) { info.style.display = "none"; return; }
      info.style.display = "";
      info.textContent = "Match vs " + (m.opponent || "?") + " · series " + m.seriesId +
        " · comp: " + (m.comp || []).join(", ");
    }

    function renderMatchChips() {
      var box = document.getElementById("matchChips");
      if (!box) return;
      box.innerHTML = "";
      mkFilterChip(box, !matchFilter, "All matches", points.length, function () {
        matchFilter = null; renderMatchChips(); renderUtilities(); updateMatchInfo();
      });
      matchesList.forEach(function (m) {
        var d = new Date(m.scheduledStart);
        var dateStr = isNaN(d) ? m.seriesId : fmtWhen(m.scheduledStart).split(",")[0];
        mkFilterChip(box, matchFilter === m.gameId,
          dateStr + " vs " + (m.opponent || "?"), m.casts, function () {
            matchFilter = m.gameId; renderMatchChips(); renderUtilities(); updateMatchInfo();
          });
      });
    }

    function renderAgentChips() {
      var box = document.getElementById("agentChips");
      if (!box) return;
      box.innerHTML = "";
      var counts = {};
      points.forEach(function (pt) { if (pt.agent) counts[pt.agent] = (counts[pt.agent] || 0) + 1; });
      var agents = Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; });
      if (agentFilter && agents.indexOf(agentFilter) === -1) agentFilter = null;
      mkFilterChip(box, !agentFilter, "All agents", points.length, function () {
        agentFilter = null; renderAgentChips(); renderUtilities();
      });
      agents.forEach(function (ag) {
        mkFilterChip(box, agentFilter === ag, ag.charAt(0).toUpperCase() + ag.slice(1), counts[ag], function () {
          agentFilter = ag; renderAgentChips(); renderUtilities();
        });
      });
    }

    function drawHeat() {
      C9.drawHeatGrid(canvas, opts.grid, setups, selected, {
        transparent: imgOk, fitStage: true, smooth: true,
        showHeat: showHeat, drawPins: false,
      });
    }

    // Wire toolbar controls
    modeClustersBtn.onclick = function () { viewMode = "clusters"; syncControlButtons(); renderUtilities(); };
    modeRawBtn.onclick = function () { viewMode = "raw"; syncControlButtons(); renderUtilities(); };
    toggleHeatBtn.onclick = function () { showHeat = !showHeat; syncControlButtons(); drawHeat(); };
    toggleLabelsBtn.onclick = function () { showLabels = !showLabels; syncControlButtons(); };
    syncControlButtons();

    // Setup cards + bars + table
    var cardsBox = document.getElementById("setupCards");
    cardsBox.innerHTML = "";
    if (!setups.length) {
      cardsBox.appendChild(el("p", "hint", "No repeated ability strategies (clusters) in this slice — deployments are diffuse. Individual tactical shapes are shown on the map."));
    }
    setups.forEach(function (s) {
      var card = el("div", "setup-card" + (s.id === selected ? " selected" : ""));
      card.dataset.setupId = String(s.id);
      var h = el("h5", null, null);
      if (s.ability) {
        var ico = document.createElement("img");
        ico.className = "card-ico";
        ico.src = "../assets/abilities/" + s.ability + ".png";
        ico.alt = label(s.ability);
        h.appendChild(ico);
      }
      h.appendChild(document.createTextNode(
        "Strategy #" + s.rank + (s.ability ? " · " + label(s.ability) : "")
      ));
      if (s.zoneName) {
        h.appendChild(el("span", "zone-tag", s.zoneName));
      }
      h.appendChild(el("span", "pct", Math.round(s.pct) + "%"));
      card.appendChild(h);
      var who = (s.players || []).slice(0, 3).map(function (pl) { return pl.name + " ×" + pl.casts; }).join(" · ");
      var metric = s.shape ? " · " + shapeMetricText(s.shape) : "";
      card.appendChild(el("p", null,
        s.roundsHit + "/" + s.roundsTotal + " rounds · " + s.casts + " deployments" + metric + (who ? " · " + who : "")));
      (s.examples || []).slice(0, 3).forEach(function (x) {
        card.appendChild(el("p", "ex", "Round " + x.round + " · " + fmtWhen(x.at) + " · series " + x.seriesId));
      });
      if ((s.examples || []).length > 3) {
        card.appendChild(el("p", "ex", "+ " + (s.examples.length - 3) + " more example rounds"));
      }
      card.addEventListener("click", function () { selectSetup(s.id, false); });
      cardsBox.appendChild(card);
    });

    function selectSetup(id, scroll) {
      selected = id;
      renderUtilities();
      Array.prototype.forEach.call(cardsBox.children, function (c) {
        c.classList.toggle("selected", String(id) === c.dataset.setupId);
      });
      if (scroll) {
        var card = cardsBox.querySelector('[data-setup-id="' + id + '"]');
        if (card) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }

    function shortSetupLabel(s) {
      var parts = ["#" + s.rank];
      if (s.ability) parts.push(label(s.ability));
      if (s.zoneName) parts.push(s.zoneName);
      return parts.join(" · ");
    }

    document.getElementById("zoneBars").innerHTML = setups.slice(0, 5).map(function (s) {
      return '<div class="bar-row"><span>' + shortSetupLabel(s) + '</span><div class="track"><div class="fill" style="width:' +
        Math.min(100, s.pct) + '%"></div></div><span class="val">' + Math.round(s.pct) + "%</span></div>";
    }).join("");
    document.getElementById("zoneTable").innerHTML = setups.slice(0, 5).map(function (s) {
      return "<tr><td>" + shortSetupLabel(s) + "</td><td>" + s.roundsHit + "</td><td>" +
        Math.round(s.pct) + "%</td><td>" + s.casts + "</td></tr>";
    }).join("");

    renderChips();
    renderMatchChips();
    renderAgentChips();
    renderUtilities();

    var res = document.getElementById("results");
    res.classList.add("show");
    requestAnimationFrame(function () { drawHeat(); });
    if (stageState && stageState.onResize) window.removeEventListener("resize", stageState.onResize);
    var onResize = function () { drawHeat(); };
    window.addEventListener("resize", onResize);
    stageState = { onResize: onResize };
  }

  function renderSummary(topSetups) {
    var list = document.getElementById("summaryList");
    if (!list) return;
    list.innerHTML = "";
    var top = (topSetups || []).slice(0, 2);
    if (!top.length) {
      list.appendChild(el("li", null, "No repeated ability strategies in this slice."));
      return;
    }
    top.forEach(function (s, i) {
      var li = document.createElement("li");
      li.appendChild(document.createTextNode(
        "#" + (i + 1) + " · " + label(s.ability) + (s.zoneName ? " — " + s.zoneName : "") + " — seen in "));
      var b = document.createElement("b");
      b.textContent = Math.round(s.pct) + "% of rounds";
      li.appendChild(b);
      li.appendChild(document.createTextNode(" (" + s.roundsHit + "/" + s.roundsTotal + " rounds)."));
      list.appendChild(li);
    });
  }

  function renderReal(p, resp) {
    document.getElementById("demoBadge").style.display = "none";
    var ev = resp.evidence || {};
    document.getElementById("evidenceChips").innerHTML =
      chip(ev.matches, "matches analyzed") + chip(ev.rounds, "rounds") +
      chip(ev.casts, "deployments counted") + chip(ev.setups, "ability strategies found") +
      chip((ev.topZonePct || 0) + "%", "top-strategy round rate");
    renderSummary(resp.setups || []);
    renderStage({
      map: (ev.map || p.map),
      mapLabels: resp.mapLabels || [],
      grid: resp.grid.values,
      setups: resp.setups || [],
      allSetups: resp.allSetups || resp.setups || [],
      matches: resp.matches || [],
      points: resp.points || [],
      defaultAbility: p.ability !== "all" ? p.ability : "all",
    });
    document.getElementById("results").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  var DEMO_AGENT = {
    trapwire: "cypher", spycam: "cypher", "cyber-cage": "cypher",
    alarmbot: "killjoy", turret: "killjoy", trademark: "chamber",
    shear: "vyse", "toxic-screen": "viper", "sonic-sensor": "deadlock",
  };

  function makeDemoShape(ab, x, y, rnd) {
    var ang = rnd() * Math.PI * 2;
    var dx = Math.cos(ang), dy = Math.sin(ang);
    if (ab === "trapwire") {
      var hw = 0.025 + rnd() * 0.02;
      return {
        kind: "tripwire", u: x, v: y,
        u1: clamp(x - dx * hw, 0.08, 0.92), v1: clamp(y - dy * hw, 0.08, 0.92),
        u2: clamp(x + dx * hw, 0.08, 0.92), v2: clamp(y + dy * hw, 0.08, 0.92),
        lengthM: +(hw * 2 * 130).toFixed(1),
      };
    }
    if (ab === "toxic-screen") {
      var len = 0.24 + rnd() * 0.16;
      return {
        kind: "toxic-screen", u: x, v: y, du: dx, dv: dy,
        u1: x, v1: y,
        u2: clamp(x + dx * len, 0.08, 0.92), v2: clamp(y + dy * len, 0.08, 0.92),
        lengthM: +(len * 130).toFixed(1),
      };
    }
    if (ab === "shear") {
      var shw = 0.025 + rnd() * 0.02;
      return {
        kind: "wall-trap", u: x, v: y,
        u1: clamp(x - dx * shw, 0.08, 0.92), v1: clamp(y - dy * shw, 0.08, 0.92),
        u2: clamp(x + dx * shw, 0.08, 0.92), v2: clamp(y + dy * shw, 0.08, 0.92),
        lengthM: +(shw * 2 * 130).toFixed(1),
      };
    }
    if (ab === "turret" || ab === "spycam") {
      // No facing cone: device orientation is not in the data (caster aim at
      // placement time is not the camera/turret facing). Point marker only.
      return { kind: "point", u: x, v: y };
    }
    if (ab === "sonic-sensor") {
      // No detection-zone rectangle: facing/extent aren't verifiable from the data.
      return { kind: "point", u: x, v: y };
    }
    var rM = ab === "trademark" ? 10.0 : (ab === "alarmbot" ? 7.0 : 4.5);
    return { kind: "radius", u: x, v: y, radiusUv: rM * 0.0075, radiusM: rM };
  }

  function renderDemo(p, isDemo) {
    var seedStr = [p.team, p.map, p.side, p.ability, p.agent, p.patch].join("|");
    var rnd = C9.seedFrom(seedStr);
    var rounds = Math.round(42 + rnd() * 90);
    var matches = Math.max(3, Math.round(rounds / (9 + rnd() * 8)));
    var topPct = Math.round(38 + rnd() * 40);
    var casts = Math.round(rounds * (1.1 + rnd() * 1.4));
    var abilityLabel = p.ability !== "all" ? label(p.ability) : "placeable utility";
    var agentLabel = p.agent !== "all" ? " (" + p.agent + ")" : "";

    document.getElementById("demoBadge").style.display = isDemo ? "" : "none";
    document.getElementById("evidenceChips").innerHTML =
      chip(matches, "matches analyzed") + chip(rounds, "rounds") + chip(casts, "deployments counted") +
      chip(topPct + "%", "top-strategy round rate") + chip(p.patch === "all" ? "All patches" : "Patch " + p.patch, "patch filter");

    var demoAbilities = ["trapwire", "toxic-screen", "spycam", "turret", "alarmbot"];
    var zones = [];
    for (var i = 0; i < 5; i++) {
      var ab = p.ability !== "all" ? p.ability : demoAbilities[i % demoAbilities.length];
      var zx = 0.2 + rnd() * 0.6, zy = 0.2 + rnd() * 0.6;
      zones.push({
        x: zx, y: zy, w: 0.08 + rnd() * 0.06, amp: i === 0 ? 1.0 : 0.45 + rnd() * 0.4,
        ability: ab, shape: makeDemoShape(ab, zx, zy, rnd),
      });
    }
    var COLS = 48, ROWS = 48, grid = [], points = [];
    for (var gy = 0; gy < ROWS; gy++) {
      var row = [];
      for (var gx = 0; gx < COLS; gx++) {
        var v = 0;
        zones.forEach(function (z) {
          var dx = (gx + 0.5) / COLS - z.x, dy = (gy + 0.5) / ROWS - z.y;
          v += z.amp * Math.exp(-((dx * dx + dy * dy) / (z.w * z.w)) * 2.4);
        });
        row.push(Math.round(v * 8 * (0.8 + rnd() * 0.4)));
      }
      grid.push(row);
    }
    for (var n = 0; n < casts; n++) {
      var zIdx = Math.floor(Math.pow(rnd(), 1.6) * zones.length);
      var z = zones[zIdx];
      var pu = clamp(z.x + (rnd() - 0.5) * z.w * 1.4, 0.06, 0.94);
      var pv = clamp(z.y + (rnd() - 0.5) * z.w * 1.4, 0.06, 0.94);
      points.push({
        u: pu, v: pv, ability: z.ability, player: "demo-player",
        agent: DEMO_AGENT[z.ability] || "cypher",
        gameId: n % 2 ? "demo-game-2" : "demo-game-1",
        seriesId: n % 2 ? "demo-2" : "demo-1",
        setupId: zIdx + 1, shape: makeDemoShape(z.ability, pu, pv, rnd),
      });
    }
    var setups = zones.slice(0, 5).map(function (z, idx) {
      var pct = Math.max(6, Math.round(topPct * (idx === 0 ? 1 : 0.78 - idx * 0.14) * (0.85 + rnd() * 0.25)));
      var examples = [];
      for (var e2 = 0; e2 < 4; e2++) {
        examples.push({
          seriesId: String(2700000 + Math.floor(rnd() * 99999)), round: 1 + Math.floor(rnd() * 24),
          at: "2025-0" + (1 + Math.floor(rnd() * 9)) + "-15T12:00:00.000Z",
        });
      }
      return {
        id: idx + 1, rank: idx + 1, ability: z.ability, zoneName: "Demo Zone",
        cx: z.x, cy: z.y, pct: pct,
        roundsHit: Math.round(rounds * pct / 100), roundsTotal: rounds,
        casts: Math.round(rounds * pct / 100 * (1 + rnd() * 1.4)),
        players: [{ name: "demo-player", casts: 10 + Math.floor(rnd() * 30) }],
        examples: examples, shape: z.shape,
      };
    });


    renderSummary(setups);
    var demoMatches = [
      { gameId: "demo-game-1", seriesId: "demo-1", scheduledStart: "2025-02-09T00:00:00Z",
        opponent: "Demo Opponent", comp: ["cypher", "killjoy", "viper", "omen", "sova"],
        casts: points.filter(function (x) { return x.gameId === "demo-game-1"; }).length, roundsHit: 12 },
      { gameId: "demo-game-2", seriesId: "demo-2", scheduledStart: "2025-03-15T00:00:00Z",
        opponent: "Demo Opponent", comp: ["cypher", "killjoy", "viper", "omen", "sova"],
        casts: points.filter(function (x) { return x.gameId === "demo-game-2"; }).length, roundsHit: 10 },
    ];
    renderStage({
      map: p.map, mapLabels: [], grid: grid, setups: setups, allSetups: setups,
      matches: demoMatches, points: points,
      defaultAbility: p.ability !== "all" ? p.ability : "all",
    });
    document.getElementById("results").scrollIntoView({ behavior: "smooth", block: "start" });
  }
})();
