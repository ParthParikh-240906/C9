"""World-to-minimap calibration and tactical utility geometry reconstruction.

Coordinate alignment
--------------------
GRID VALORANT coordinates (and the ability spatial supplement's
`interpolated.position` / `interpolated.view`) are in official Riot Unreal
Engine world units (1 unit = 1 cm). Valorant-API exposes the exact per-map
world-to-minimap affine calibration (`xMultiplier`, `yMultiplier`,
`xScalarToAdd`, `yScalarToAdd`) for each 1024x1024 minimap PNG. Crucially,
minimap horizontal `u` comes from world `y`, and vertical `v` comes from
world `x`:

    u = y * xMultiplier + xScalarToAdd
    v = x * yMultiplier + yScalarToAdd

Tactical shapes
---------------
Using each cast's `(x, y)` + horizontal aim `(vx, vy, vz)` together with the
minimap PNG's playable-floor / wall-outline mask, we reconstruct realistic
tactical geometry for every placeable utility:
- `trapwire`     (Cypher): wall-to-wall tripwire with 2 anchor endpoints
- `toxic-screen` (Viper) : single straight emitter line clipped to map terrain
- `shear`        (Vyse)  : wall-to-wall indestructible wall trap line
- `turret`       (KJ)    : ground placement point. NO facing cone: the feed has no
                          turret orientation (it can be rotated before placement),
                          and caster aim at cast time is not the turret's facing.
- `spycam`       (Cypher): wall-snapped camera position. NO viewing cone: same
                          reason — supplement `view` is Cypher's aim while placing,
                          not the camera's final facing, which the data doesn't record.
- `sonic-sensor` (DL)    : wall-snapped sensor position only. NO detection-zone
                          rectangle: its facing/extent aren't in the data and the
                          wall-normal inference wasn't verifiable, so don't draw one.
- `alarmbot`     (KJ)    : ground placement + 7 m true-scale detection ring
- `trademark`    (Chmbr) : ground placement + 10 m true-scale detection ring
- `cyber-cage`   (Cypher): short-toss placement + 4.5 m true-scale smoke ring
"""
import json
import math
import struct
import threading
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAPS_DIR = ROOT / "frontend" / "assets" / "maps"
MAPS_JSON_PATH = MAPS_DIR / "maps.json"

_calib_lock = threading.Lock()
_calib_cache = None
_calib_mtime = 0.0

_mask_lock = threading.Lock()
_mask_cache = {}  # map_name -> (W, H, playable_bytes, wall_bytes)


# --------------------------------------------------------------------------
# Map calibration & callouts
# --------------------------------------------------------------------------
def load_map_calibs():
    global _calib_cache, _calib_mtime
    with _calib_lock:
        try:
            mt = MAPS_JSON_PATH.stat().st_mtime
        except OSError:
            return {}
        if _calib_cache is not None and mt == _calib_mtime:
            return _calib_cache
        raw = json.loads(MAPS_JSON_PATH.read_text(encoding="utf-8"))
        _calib_cache = {k.lower(): v for k, v in raw.items()}
        _calib_mtime = mt
        return _calib_cache


def get_map_calib(map_name):
    return load_map_calibs().get((map_name or "").strip().lower())


def world_to_minimap(map_name, x, y, fallback_bounds=None):
    """Convert Riot/GRID world (x, y) cm to normalized minimap (u, v) in [0, 1]."""
    c = get_map_calib(map_name)
    if c and c.get("xMultiplier") is not None and c.get("yMultiplier") is not None:
        u = y * c["xMultiplier"] + c["xScalarToAdd"]
        v = x * c["yMultiplier"] + c["yScalarToAdd"]
        return (u, v)
    if fallback_bounds:
        min_x, min_y, max_x, max_y = fallback_bounds
        span_x = (max_x - min_x) or 1.0
        span_y = (max_y - min_y) or 1.0
        return ((x - min_x) / span_x, 1.0 - (y - min_y) / span_y)
    return (0.5, 0.5)


def view_to_minimap_dir(map_name, vx, vy):
    """Convert horizontal world aim vector (vx, vy) to unit minimap direction (du, dv)."""
    if vx is None or vy is None:
        return (0.0, 0.0)
    c = get_map_calib(map_name)
    if c and c.get("xMultiplier") is not None and c.get("yMultiplier") is not None:
        du = vy * c["xMultiplier"]
        dv = vx * c["yMultiplier"]
    else:
        du, dv = float(vx), -float(vy)
    mag = math.hypot(du, dv)
    if mag < 1e-9:
        return (0.0, 0.0)
    return (du / mag, dv / mag)


def cm_to_uv(map_name, cm):
    """Convert world distance in cm to normalized minimap UV length."""
    c = get_map_calib(map_name)
    if c and c.get("xMultiplier"):
        return abs(c["xMultiplier"]) * cm
    return cm / 13000.0


def get_map_labels(map_name):
    c = get_map_calib(map_name)
    if not c:
        return []
    return c.get("labels") or []


def nearest_callout(map_name, u, v):
    """Return the nearest Valorant map callout label (e.g. 'C Long', 'A Site')."""
    c = get_map_calib(map_name)
    if not c:
        return None
    callouts = c.get("callouts") or []
    best_name, best_d = None, 1e9
    for co in callouts:
        du = co["u"] - u
        dv = co["v"] - v
        d = du * du + dv * dv
        if d < best_d:
            best_d = d
            best_name = co.get("name")
    return best_name


# --------------------------------------------------------------------------
# Minimap PNG playable / wall masks (cached per map)
# --------------------------------------------------------------------------
def _decode_png_rgba(path):
    """Return (W, H, rgba_bytes) using Pillow, with a pure-Python fallback."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            rgba = im.convert("RGBA")
            return rgba.size[0], rgba.size[1], rgba.tobytes()
    except ImportError:
        pass

    raw = Path(path).read_bytes()
    pos = 8
    idat = bytearray()
    w = h = color_type = 0
    while pos < len(raw):
        ln, ctype = struct.unpack(">I4s", raw[pos:pos + 8])
        chunk = raw[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if ctype == b"IHDR":
            w, h, _bd, color_type = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    decomp = zlib.decompress(bytes(idat))
    bpp = 4 if color_type == 6 else (3 if color_type == 2 else 1)
    stride = w * bpp
    recon = bytearray(h * stride)
    i = 0
    for y in range(h):
        flt = decomp[i]
        i += 1
        row_start = y * stride
        for x in range(stride):
            val = decomp[i]
            i += 1
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[row_start - stride + x] if y > 0 else 0
            c = recon[row_start - stride + x - bpp] if (x >= bpp and y > 0) else 0
            if flt == 0:
                r = val
            elif flt == 1:
                r = (val + a) & 0xFF
            elif flt == 2:
                r = (val + b) & 0xFF
            elif flt == 3:
                r = (val + ((a + b) >> 1)) & 0xFF
            else:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                r = (val + pr) & 0xFF
            recon[row_start + x] = r
    if bpp == 4:
        return w, h, bytes(recon)
    out = bytearray(w * h * 4)
    for idx in range(w * h):
        if bpp == 3:
            out[idx * 4:idx * 4 + 3] = recon[idx * 3:idx * 3 + 3]
        else:
            v = recon[idx]
            out[idx * 4:idx * 4 + 3] = bytes((v, v, v))
        out[idx * 4 + 3] = 255
    return w, h, bytes(out)


def _get_map_mask(map_name):
    slug = (map_name or "").strip().lower()
    with _mask_lock:
        if slug in _mask_cache:
            return _mask_cache[slug]
    png_path = MAPS_DIR / f"{slug}.png"
    if not png_path.is_file():
        with _mask_lock:
            _mask_cache[slug] = None
        return None
    W, H, data = _decode_png_rgba(png_path)
    n = W * H
    playable = bytearray(n)
    wall = bytearray(n)
    # Build playable/wall binary masks:
    # - Transparent pixels (a < 30) and Bind's teal teleporter arrows outside the
    #   map (g - r > 35 and b - r > 20) are non-playable / solid void.
    # - Crisp white wall borders (r > 195, g > 195, b > 195) are solid walls.
    # - Mid-gray / olive site pixels are playable floor.
    for idx in range(n):
        off = idx * 4
        r = data[off]
        g = data[off + 1]
        b = data[off + 2]
        a = data[off + 3]
        if a < 30 or (g - r > 35 and b - r > 20):
            wall[idx] = 1
        elif r > 195 and g > 195 and b > 195:
            wall[idx] = 1
        else:
            playable[idx] = 1
    res = (W, H, bytes(playable), bytes(wall))
    with _mask_lock:
        _mask_cache[slug] = res
    return res


# --------------------------------------------------------------------------
# Raycasting helpers (pixel coordinates on minimap mask)
# --------------------------------------------------------------------------
def _raycast_wall(playable, wall, W, H, x0, y0, dx, dy, min_px, max_px):
    """Return first wall hit (hx, hy, dist_px) from (x0, y0) along unit (dx, dy)."""
    step = 0.75
    t = min_px
    seen_playable = False
    while t <= max_px:
        x = x0 + dx * t
        y = y0 + dy * t
        ix, iy = int(round(x)), int(round(y))
        if ix < 1 or iy < 1 or ix >= W - 1 or iy >= H - 1:
            return None
        idx = iy * W + ix
        if playable[idx]:
            seen_playable = True
        elif wall[idx] and (seen_playable or t >= min_px + 2.0):
            return (x, y, t)
        t += step
    return None


def _wall_normal(playable, W, H, hx, hy, ref_dx, ref_dy):
    """Estimate inward surface normal (pointing into playable floor) at (hx, hy)."""
    ix, iy = int(round(hx)), int(round(hy))
    gx = gy = 0.0
    rad = 5
    for dy in range(-rad, rad + 1):
        ny = iy + dy
        if ny < 0 or ny >= H:
            continue
        row = ny * W
        for dx in range(-rad, rad + 1):
            nx = ix + dx
            if nx < 0 or nx >= W:
                continue
            if playable[row + nx]:
                w = 1.0 / (dx * dx + dy * dy + 1.0)
                gx += dx * w
                gy += dy * w
    mag = math.hypot(gx, gy)
    if mag < 1e-4:
        return (-ref_dx, -ref_dy)
    nx, ny = gx / mag, gy / mag
    # Check that stepping 3px along normal enters playable space; otherwise point back to caster
    tx, ty = int(round(hx + nx * 3.0)), int(round(hy + ny * 3.0))
    if not (0 <= tx < W and 0 <= ty < H and playable[ty * W + tx]):
        return (-ref_dx, -ref_dy)
    return (nx, ny)


def _clamp_floor_point(playable, wall, W, H, px0, py0, dx, dy, target_px):
    """Place a ground gadget `target_px` ahead along (dx, dy), stopping short of walls."""
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return (px0, py0)
    hit = _raycast_wall(playable, wall, W, H, px0, py0, dx, dy, 1.5, target_px)
    dist = max(0.0, hit[2] - 2.5) if hit else target_px
    x = px0 + dx * dist
    y = py0 + dy * dist
    ix, iy = int(round(x)), int(round(y))
    if 0 <= ix < W and 0 <= iy < H and playable[iy * W + ix]:
        return (x, y)
    return (px0, py0)


def _compute_wall_span(playable, wall, W, H, px0, py0, dx, dy, px_per_cm,
                       max_deploy_cm, max_wire_cm):
    """Reconstruct wall-to-wall endpoints (x1, y1, x2, y2) for Trapwire / Shear."""
    min_wire_px = 100.0 * px_per_cm
    max_wire_px = max_wire_cm * px_per_cm

    if abs(dx) > 1e-6 or abs(dy) > 1e-6:
        hit1 = _raycast_wall(playable, wall, W, H, px0, py0, dx, dy,
                             2.0, max_deploy_cm * px_per_cm)
    else:
        hit1 = None

    if hit1:
        h1x, h1y, _d1 = hit1
        nx, ny = _wall_normal(playable, W, H, h1x, h1y, dx, dy)
        # Candidate directions: gradient normal +- small angles PLUS nearest cardinal
        # axes (prevents 90-degree corners from shooting 45° diagonally across a lobby).
        candidates = []
        for deg in (0, -8, 8, -16, 16):
            rad = math.radians(deg)
            ca, sa = math.cos(rad), math.sin(rad)
            candidates.append((nx * ca - ny * sa, nx * sa + ny * ca, abs(deg)))
        for cx, cy in ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
            dot = nx * cx + ny * cy
            if dot >= 0.55:  # within ~56° of inward normal
                ang = math.degrees(math.acos(min(1.0, max(-1.0, dot))))
                candidates.append((cx, cy, ang))

        best = None
        for rx, ry, ang_diff in candidates:
            sx, sy = h1x + rx * 2.5, h1y + ry * 2.5
            six, siy = int(round(sx)), int(round(sy))
            if not (0 <= six < W and 0 <= siy < H and playable[siy * W + six]):
                continue
            hit2 = _raycast_wall(playable, wall, W, H, sx, sy, rx, ry, 1.5, max_wire_px)
            if not hit2:
                continue
            dist_px = hit2[2] + 2.5
            if dist_px < min_wire_px or dist_px > max_wire_px:
                continue
            dist_cm = dist_px / px_per_cm
            # Favor compact realistic choke widths closely aligned with the wall normal
            score = dist_cm + 14.0 * ang_diff
            if best is None or score < best[0]:
                best = (score, h1x, h1y, hit2[0], hit2[1])
        if best:
            return (best[1], best[2], best[3], best[4])

    # Fallback: narrowest wall-to-wall choke passing near the estimated deployment point
    fwd = min(220.0 * px_per_cm, (hit1[2] * 0.5) if hit1 else 220.0 * px_per_cm)
    ax, ay = _clamp_floor_point(playable, wall, W, H, px0, py0, dx, dy, fwd)
    best_choke = None
    max_half = (max_wire_cm * 0.6) * px_per_cm
    for deg in range(0, 180, 10):
        rad = math.radians(deg)
        rx, ry = math.cos(rad), math.sin(rad)
        ha = _raycast_wall(playable, wall, W, H, ax, ay, rx, ry, 1.5, max_half)
        hb = _raycast_wall(playable, wall, W, H, ax, ay, -rx, -ry, 1.5, max_half)
        if ha and hb:
            span = ha[2] + hb[2]
            if min_wire_px <= span <= max_wire_px:
                if best_choke is None or span < best_choke[0]:
                    best_choke = (span, ha[0], ha[1], hb[0], hb[1])
    if best_choke:
        return (best_choke[1], best_choke[2], best_choke[3], best_choke[4])

    # Final fallback: 3.5 m span perpendicular to aim direction
    half = 175.0 * px_per_cm
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        dx, dy = 0.0, -1.0
    return (ax - dy * half, ay + dx * half, ax + dy * half, ay - dx * half)


# Bind teleporters (minimap uv centres from maps.json callouts): A Short TP <-> B Short/Hookah,
# B Long TP -> outside A Bath. Toxic Screen aimed through a teleporter continues out of the
# paired exit in the same direction with its remaining length (well-known Bind walls:
# B Garden -> TP -> A Bath; A Short -> TP -> Hookah/B Garden).
BIND_PORTALS = [
    ((0.6058, 0.4111), (0.1507, 0.4349)),  # A Teleporter -> B Teleporter (Hookah side)
    ((0.1507, 0.4349), (0.6058, 0.4111)),  # B Teleporter -> A Bath side
]
_PORTAL_RADIUS_CM = 170.0


def _trace_toxic_screen_segments(playable, W, H, px0, py0, dx, dy, vz, px_per_cm, map_name):
    """Trace Toxic Screen emitter line as pixel segments [(x1,y1,x2,y2), ...].

    Straight ray clipped to playable terrain, with Bind teleporter jumps: when the
    ray passes through a teleporter entrance, the remaining wall resumes at the
    paired exit portal continuing in the same direction.
    """
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return [(px0, py0, px0 + 1800.0 * px_per_cm, py0)]
    max_cm = 6000.0  # official 60 m max emitter line length
    if vz is not None and vz < -0.2:
        max_cm = max(1400.0, 6000.0 * max(0.25, 1.0 + vz * 1.35))
    max_px = max_cm * px_per_cm
    portals = BIND_PORTALS if (map_name or "").strip().lower() == "bind" else []
    portal_px = [((ex * W, ey * H), (xx * W, yy * H)) for (ex, ey), (xx, yy) in portals]
    radius_px = _PORTAL_RADIUS_CM * px_per_cm

    segments = []
    ox, oy = px0, py0          # ray origin for current segment
    consumed = 0.0             # emitter distance already spent (px)
    jumped = False
    cooldown_until = -1.0      # ignore portals until this consumed distance
    step = 1.5
    first_emitter = 120.0 * px_per_cm

    while True:
        first_pt = None
        last_pt = None
        s = first_emitter if not segments else 0.0
        seg_progress = s
        jump_exit = None
        while consumed + (seg_progress - first_emitter) <= max_px if not segments else consumed + seg_progress <= max_px:
            x = ox + dx * seg_progress
            y = oy + dy * seg_progress
            ix, iy = int(round(x)), int(round(y))
            if ix < 0 or iy < 0 or ix >= W or iy >= H:
                break
            if playable[iy * W + ix]:
                if first_pt is None:
                    first_pt = (x, y)
                last_pt = (x, y)
            total_now = consumed + seg_progress
            if portals and not jumped and total_now > cooldown_until and total_now > 100.0 * px_per_cm:
                hit_exit = None
                for (enx, eny), (xxx, yyy) in portal_px:
                    if math.hypot(x - enx, y - eny) <= radius_px:
                        hit_exit = (xxx, yyy)
                        break
                if hit_exit is not None:
                    jump_exit = hit_exit
                    consumed = total_now
                    break
            seg_progress += step
        seg_end_considered = consumed + seg_progress - (first_emitter if not segments else 0.0)
        if first_pt is not None and last_pt is not None:
            segments.append((first_pt[0], first_pt[1], last_pt[0], last_pt[1]))
        if jump_exit is None:
            break
        # resume at paired exit, same direction, remaining length budget
        ox, oy = jump_exit
        jumped = True
        cooldown_until = consumed + 300.0 * px_per_cm
        if consumed >= max_px:
            break

    if not segments:
        return [(px0, py0, px0 + dx * 2000.0 * px_per_cm, py0 + dy * 2000.0 * px_per_cm)]
    # Ensure a minimum visible total length (~6 m) even in tight corners (single-segment case)
    if len(segments) == 1:
        (x1, y1, x2, y2) = segments[0]
        if math.hypot(x2 - x1, y2 - y1) < 400.0 * px_per_cm:
            end_t = min(max_px, 1200.0 * px_per_cm)
            return [(px0, py0, px0 + dx * end_t, py0 + dy * end_t)]
    return segments


def _compute_toxic_screen_line(playable, W, H, px0, py0, dx, dy, vz, px_per_cm):
    """Legacy single-segment wrapper (first trace segment)."""
    segs = _trace_toxic_screen_segments(playable, W, H, px0, py0, dx, dy, vz, px_per_cm, "")
    return segs[0] if segs else (px0, py0, px0, py0)


# --------------------------------------------------------------------------
# Public shape reconstruction API
# --------------------------------------------------------------------------
def compute_ability_shape(map_name, ability, x, y, vx=None, vy=None, vz=None,
                          fallback_bounds=None):
    """Return an aligned minimap tactical shape dict for one ability deployment."""
    u0, v0 = world_to_minimap(map_name, x, y, fallback_bounds=fallback_bounds)
    du, dv = view_to_minimap_dir(map_name, vx, vy)
    mask = _get_map_mask(map_name)
    uv_per_cm = cm_to_uv(map_name, 1.0)

    def r4(val):
        return round(float(val), 4)

    # Without mask (only if PNG missing), return simple aligned geometry
    if mask is None:
        if ability == "toxic-screen":
            span = 4000.0 * uv_per_cm
            u2 = min(0.98, max(0.02, u0 + du * span))
            v2 = min(0.98, max(0.02, v0 + dv * span))
            return {
                "kind": "toxic-screen",
                "u1": r4(u0), "v1": r4(v0), "u2": r4(u2), "v2": r4(v2),
                "u": r4(u0), "v": r4(v0), "du": r4(du), "dv": r4(dv),
                "lengthM": round(math.hypot(u2 - u0, v2 - v0) / (uv_per_cm * 100.0), 1),
            }
        if ability in ("trapwire", "shear"):
            half = 175.0 * uv_per_cm
            ddx, ddy = (du, dv) if (du or dv) else (0.0, -1.0)
            return {
                "kind": "tripwire" if ability == "trapwire" else "wall-trap",
                "u1": r4(u0 - ddy * half), "v1": r4(v0 + ddx * half),
                "u2": r4(u0 + ddy * half), "v2": r4(v0 - ddx * half),
                "u": r4(u0), "v": r4(v0), "casterU": r4(u0), "casterV": r4(v0),
                "lengthM": 3.5,
            }
        return {"kind": "point", "u": r4(u0), "v": r4(v0)}

    W, H, playable, wall = mask
    px0, py0 = u0 * W, v0 * H
    px_per_cm = uv_per_cm * W

    if ability == "trapwire":
        x1, y1, x2, y2 = _compute_wall_span(
            playable, wall, W, H, px0, py0, du, dv, px_per_cm,
            max_deploy_cm=1400.0, max_wire_cm=1500.0,
        )
        u1, v1, u2, v2 = x1 / W, y1 / H, x2 / W, y2 / H
        length_m = math.hypot(x2 - x1, y2 - y1) / (px_per_cm * 100.0)
        return {
            "kind": "tripwire",
            "u1": r4(u1), "v1": r4(v1), "u2": r4(u2), "v2": r4(v2),
            "u": r4((u1 + u2) * 0.5), "v": r4((v1 + v2) * 0.5),
            "casterU": r4(u0), "casterV": r4(v0),
            "lengthM": round(length_m, 1),
        }

    if ability == "toxic-screen":
        segs_px = _trace_toxic_screen_segments(
            playable, W, H, px0, py0, du, dv, vz, px_per_cm, map_name,
        )
        x1, y1 = segs_px[0][0], segs_px[0][1]
        x2, y2 = segs_px[-1][2], segs_px[-1][3]
        u1, v1, u2, v2 = x1 / W, y1 / H, x2 / W, y2 / H
        length_m = sum(
            math.hypot(sx2 - sx1, sy2 - sy1) for sx1, sy1, sx2, sy2 in segs_px
        ) / (px_per_cm * 100.0)
        return {
            "kind": "toxic-screen",
            "u1": r4(u1), "v1": r4(v1), "u2": r4(u2), "v2": r4(v2),
            "segments": [[r4(sx1 / W), r4(sy1 / H), r4(sx2 / W), r4(sy2 / H)]
                         for sx1, sy1, sx2, sy2 in segs_px],
            "u": r4(u1), "v": r4(v1),
            "casterU": r4(u0), "casterV": r4(v0),
            "du": r4(du), "dv": r4(dv),
            "lengthM": round(length_m, 1),
        }

    if ability == "shear":
        x1, y1, x2, y2 = _compute_wall_span(
            playable, wall, W, H, px0, py0, du, dv, px_per_cm,
            max_deploy_cm=1400.0, max_wire_cm=1200.0,
        )
        u1, v1, u2, v2 = x1 / W, y1 / H, x2 / W, y2 / H
        length_m = math.hypot(x2 - x1, y2 - y1) / (px_per_cm * 100.0)
        return {
            "kind": "wall-trap",
            "u1": r4(u1), "v1": r4(v1), "u2": r4(u2), "v2": r4(v2),
            "u": r4((u1 + u2) * 0.5), "v": r4((v1 + v2) * 0.5),
            "casterU": r4(u0), "casterV": r4(v0),
            "lengthM": round(length_m, 1),
        }

    if ability == "turret":
        # Placement point only — do NOT draw a facing cone (see module docstring).
        gx, gy = _clamp_floor_point(playable, wall, W, H, px0, py0, du, dv, 220.0 * px_per_cm)
        return {
            "kind": "point",
            "u": r4(gx / W), "v": r4(gy / H),
            "casterU": r4(u0), "casterV": r4(v0),
        }

    if ability == "spycam":
        # Wall-snapped position only — no viewing cone (see module docstring).
        hit = None
        if abs(du) > 1e-6 or abs(dv) > 1e-6:
            hit = _raycast_wall(playable, wall, W, H, px0, py0, du, dv, 2.0, 1200.0 * px_per_cm)
        hx, hy = (hit[0], hit[1]) if hit else (px0, py0)
        return {
            "kind": "point",
            "u": r4(hx / W), "v": r4(hy / H),
            "casterU": r4(u0), "casterV": r4(v0),
        }

    if ability == "sonic-sensor":
        hit = None
        if abs(du) > 1e-6 or abs(dv) > 1e-6:
            hit = _raycast_wall(playable, wall, W, H, px0, py0, du, dv, 2.0, 1000.0 * px_per_cm)
        if hit:
            hx, hy, _ = hit
            nx, ny = _wall_normal(playable, W, H, hx, hy, du, dv)
        else:
            hx, hy = px0, py0
            nx, ny = (du, dv) if (du or dv) else (0.0, -1.0)
        # Position only — no detection-zone rectangle (see module docstring).
        return {
            "kind": "point",
            "u": r4(hx / W), "v": r4(hy / H),
            "casterU": r4(u0), "casterV": r4(v0),
        }

    # Circular ground devices: alarmbot (7 m), trademark (10 m), cyber-cage (4.5 m)
    if ability == "alarmbot":
        gx, gy = _clamp_floor_point(playable, wall, W, H, px0, py0, du, dv, 220.0 * px_per_cm)
        return {
            "kind": "radius",
            "u": r4(gx / W), "v": r4(gy / H),
            "casterU": r4(u0), "casterV": r4(v0),
            "radiusUv": r4(700.0 * uv_per_cm),
            "radiusM": 7.0,
        }

    if ability == "trademark":
        gx, gy = _clamp_floor_point(playable, wall, W, H, px0, py0, du, dv, 220.0 * px_per_cm)
        return {
            "kind": "radius",
            "u": r4(gx / W), "v": r4(gy / H),
            "casterU": r4(u0), "casterV": r4(v0),
            "radiusUv": r4(1000.0 * uv_per_cm),
            "radiusM": 10.0,
        }

    if ability == "cyber-cage":
        gx, gy = _clamp_floor_point(playable, wall, W, H, px0, py0, du, dv, 380.0 * px_per_cm)
        return {
            "kind": "radius",
            "u": r4(gx / W), "v": r4(gy / H),
            "casterU": r4(u0), "casterV": r4(v0),
            "radiusUv": r4(450.0 * uv_per_cm),
            "radiusM": 4.5,
        }

    return {"kind": "point", "u": r4(u0), "v": r4(v0)}


def representative_shape(map_name, ability, cluster_rows, cluster_shapes, fallback_bounds=None):
    """Compute one crisp representative tactical shape for a clustered setup."""
    if not cluster_rows:
        return None
    if len(cluster_rows) == 1:
        return dict(cluster_shapes[0])

    # For Toxic Screen: mean origin + circular-mean direction -> crisp single center wall
    if ability == "toxic-screen":
        mx = sum(r["x"] for r in cluster_rows) / len(cluster_rows)
        my = sum(r["y"] for r in cluster_rows) / len(cluster_rows)
        vxs = [r["vx"] for r in cluster_rows if r["vx"] is not None and r["vy"] is not None]
        vys = [r["vy"] for r in cluster_rows if r["vx"] is not None and r["vy"] is not None]
        vzs = [r["vz"] for r in cluster_rows if r["vz"] is not None]
        if vxs:
            # Normalize each horizontal aim before averaging so steep pitches don't under-weight
            sx = sy = 0.0
            for vx, vy in zip(vxs, vys):
                h = math.hypot(vx, vy)
                if h > 1e-6:
                    sx += vx / h
                    sy += vy / h
            mvz = (sum(vzs) / len(vzs)) if vzs else 0.0
            return compute_ability_shape(
                map_name, ability, mx, my, sx, sy, mvz, fallback_bounds=fallback_bounds,
            )

    # For wall-to-wall traps (trapwire, shear): pick the medoid real shape closest to the
    # cluster's median midpoint & wire orientation so endpoints stay snapped to real walls.
    if ability in ("trapwire", "shear"):
        us = sorted(s["u"] for s in cluster_shapes)
        vs = sorted(s["v"] for s in cluster_shapes)
        med_u = us[len(us) // 2]
        med_v = vs[len(vs) // 2]
        # Orientation-doubled circular mean (wires are undirected: angle theta == theta + pi)
        c2 = s2 = 0.0
        for s in cluster_shapes:
            ang = math.atan2(s["v2"] - s["v1"], s["u2"] - s["u1"])
            c2 += math.cos(2.0 * ang)
            s2 += math.sin(2.0 * ang)
        mean_ang = 0.5 * math.atan2(s2, c2)
        best_s = cluster_shapes[0]
        best_score = 1e9
        for s in cluster_shapes:
            pos_d = math.hypot(s["u"] - med_u, s["v"] - med_v)
            ang = math.atan2(s["v2"] - s["v1"], s["u2"] - s["u1"])
            # Undirected angular distance in [0, pi/2]
            diff = abs(math.sin(ang - mean_ang))
            # Mild preference for realistic compact spans over wide outliers
            len_pen = max(0.0, (s.get("lengthM", 4.0) - 9.0)) * 0.008
            score = pos_d + 0.03 * diff + len_pen
            if score < best_score:
                best_score = score
                best_s = s
        return dict(best_s)

    # For wall-mounted & directional gadgets (spycam, sonic-sensor, turret): medoid shape
    # preserves exact wall snap and orientation while reflecting the modal placement.
    if ability in ("spycam", "sonic-sensor", "turret"):
        us = sorted(s["u"] for s in cluster_shapes)
        vs = sorted(s["v"] for s in cluster_shapes)
        med_u, med_v = us[len(us) // 2], vs[len(vs) // 2]
        dx_sum = sum(s.get("du", 0.0) for s in cluster_shapes)
        dy_sum = sum(s.get("dv", 0.0) for s in cluster_shapes)
        dmag = math.hypot(dx_sum, dy_sum) or 1.0
        mdx, mdy = dx_sum / dmag, dy_sum / dmag
        best_s = cluster_shapes[0]
        best_score = 1e9
        for s in cluster_shapes:
            pos_d = math.hypot(s["u"] - med_u, s["v"] - med_v)
            dot = s.get("du", 0.0) * mdx + s.get("dv", 0.0) * mdy
            score = pos_d + 0.025 * (1.0 - dot)
            if score < best_score:
                best_score = score
                best_s = s
        return dict(best_s)

    # For circular ground devices (alarmbot, trademark, cyber-cage): mean position snapped
    mx = sum(r["x"] for r in cluster_rows) / len(cluster_rows)
    my = sum(r["y"] for r in cluster_rows) / len(cluster_rows)
    vxs = [r["vx"] for r in cluster_rows if r["vx"] is not None]
    vys = [r["vy"] for r in cluster_rows if r["vy"] is not None]
    mvx = (sum(vxs) / len(vxs)) if vxs else 0.0
    mvy = (sum(vys) / len(vys)) if vys else 0.0
    return compute_ability_shape(
        map_name, ability, mx, my, mvx, mvy, 0.0, fallback_bounds=fallback_bounds,
    )
