"""Download UI assets (ability icons + minimap images) from the public
Valorant-API (https://valorant-api.com) into frontend/assets/.

Assets are Riot Games game assets served by the community Valorant-API from
their CDN; stored here for the hackathon project UI with attribution in
frontend/assets/ATTRIBUTION.md. Re-run to refresh:
    python3 -m backend.fetch_assets
"""
import json
import struct
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "frontend" / "assets"
MAPS_13 = ["haven", "lotus", "split", "ascent", "pearl", "bind", "sunset",
           "icebox", "fracture", "corrode", "breeze", "abyss", "summit"]
# GRID ability id -> in-game display name used by Valorant-API
PLACEABLE = {
    "trapwire": "Trapwire",
    "spycam": "Spycam",
    "cyber-cage": "Cyber Cage",
    "alarmbot": "Alarmbot",
    "turret": "Turret",
    "trademark": "Trademark",
    "shear": "Shear",
    "toxic-screen": "Toxic Screen",
    "sonic-sensor": "Sonic Sensor",
}
UA = {"User-Agent": "c9-tactical-scouting-hackathon/1.0"}


def fetch_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def download(url, dest):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return len(data)


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) == 24 and head[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", head[16:24])
        return w, h
    return None


def _extract_map_labels(png_path, m):
    """Derive clean site (A/B/C) and spawn (ATK/DEF) minimap UV labels.

    Uses Valorant-API's official world->minimap calibration:
        u = y * xMultiplier + xScalarToAdd
        v = x * yMultiplier + yScalarToAdd
    Site badges snap to the geometric centroid of their olive-tinted site area
    in the minimap PNG (Valorant-API site callout anchors sometimes sit on a
    corner); spawn badges snap inward onto nearby playable pixels if needed.
    """
    xM, yM = m.get("xMultiplier"), m.get("yMultiplier")
    xS, yS = m.get("xScalarToAdd"), m.get("yScalarToAdd")
    if not (xM and yM and xS is not None and yS is not None):
        return [], []

    def to_uv(loc):
        return (loc["y"] * xM + xS, loc["x"] * yM + yS)

    callouts = []
    raw_sites = []
    raw_spawns = []
    for c in m.get("callouts") or []:
        loc = c.get("location") or {}
        if "x" not in loc or "y" not in loc:
            continue
        sr = (c.get("superRegionName") or "").strip()
        rn = (c.get("regionName") or "").strip()
        u, v = to_uv(loc)
        name = f"{sr} {rn}".strip() if sr and sr.lower() not in rn.lower() else (rn or sr)
        callouts.append({"name": name, "region": rn, "superRegion": sr,
                         "u": round(u, 4), "v": round(v, 4)})
        if rn == "Site" and sr in ("A", "B", "C"):
            raw_sites.append((sr, u, v))
        elif rn == "Spawn":
            if "attacker" in sr.lower():
                raw_spawns.append(("ATK", u, v))
            elif "defender" in sr.lower():
                raw_spawns.append(("DEF", u, v))

    # Snap site labels to olive-tinted site blob centroids from the PNG when PIL is available
    blobs = []
    im_px = None
    W = H = 0
    if png_path and png_path.is_file():
        try:
            from PIL import Image
            im = Image.open(png_path).convert("RGBA")
            W, H = im.size
            im_px = im.load()
            step = 4
            pts = []
            for y in range(0, H, step):
                for x in range(0, W, step):
                    r, g, b, a = im_px[x, y]
                    if a > 200 and (r - b) >= 14 and (g - b) >= 12 and r < 190:
                        pts.append((x, y))
            visited = [False] * len(pts)
            for i in range(len(pts)):
                if visited[i]:
                    continue
                stack = [i]
                visited[i] = True
                comp = []
                while stack:
                    cur = stack.pop()
                    comp.append(pts[cur])
                    cx, cy = pts[cur]
                    for j in range(len(pts)):
                        if not visited[j] and abs(pts[j][0] - cx) <= 24 and abs(pts[j][1] - cy) <= 24:
                            visited[j] = True
                            stack.append(j)
                if len(comp) >= 15:
                    blobs.append((
                        sum(p[0] for p in comp) / len(comp) / W,
                        sum(p[1] for p in comp) / len(comp) / H,
                    ))
        except Exception:
            im_px = None

    labels = []
    used_blobs = set()
    for code, u, v in sorted(raw_sites, key=lambda t: t[0]):
        su, sv = u, v
        if blobs:
            best_i, best_d = None, 1e9
            for idx, (bu, bv) in enumerate(blobs):
                if idx in used_blobs:
                    continue
                d = (bu - u) ** 2 + (bv - v) ** 2
                if d < best_d:
                    best_d, best_i = d, idx
            if best_i is not None and best_d < 0.04:  # within 0.2 UV of callout
                used_blobs.add(best_i)
                su, sv = blobs[best_i]
        labels.append({"label": code, "kind": "site", "u": round(su, 4), "v": round(sv, 4)})

    for code, u, v in raw_spawns:
        su, sv = u, v
        if im_px is not None:
            ix = min(W - 1, max(0, int(u * W)))
            iy = min(H - 1, max(0, int(v * H)))
            if im_px[ix, iy][3] < 40:
                # Nudge onto nearby playable spawn centroid (expanding radius up to 200 px)
                for rad in (70, 140, 220):
                    sx = sy = cnt = 0
                    for dy in range(-rad, rad + 1, 4):
                        ny = iy + dy
                        if ny < 0 or ny >= H:
                            continue
                        for dx in range(-rad, rad + 1, 4):
                            nx = ix + dx
                            if nx < 0 or nx >= W:
                                continue
                            r, g, b, a = im_px[nx, ny]
                            if a > 200 and not (r > 195 and g > 195 and b > 195) and (g - r) <= 35:
                                sx += nx
                                sy += ny
                                cnt += 1
                    if cnt >= 20:
                        su = (sx / cnt) / W
                        sv = (sy / cnt) / H
                        break
        su = min(0.94, max(0.06, su))
        sv = min(0.94, max(0.06, sv))
        labels.append({"label": code, "kind": "spawn", "u": round(su, 4), "v": round(sv, 4)})

    return labels, callouts


def main():
    # ---- ability icons ----
    agents = fetch_json("https://valorant-api.com/v1/agents?language=en-US&isPlayableCharacter=true")["data"]
    icon_by_name = {}
    for ag in agents:
        for ab in ag.get("abilities") or []:
            name = (ab.get("displayName") or "").lower()  # API casing varies ("ALARMBOT")
            icon = ab.get("displayIcon")
            if name and icon and name not in icon_by_name:
                icon_by_name[name] = icon
    print("--- ability icons ---")
    for grid_id, disp in PLACEABLE.items():
        url = icon_by_name.get(disp.lower())
        dest = OUT / "abilities" / f"{grid_id}.png"
        if not url:
            print(f"MISSING {grid_id} ({disp})")
            continue
        n = download(url, dest)
        print(f"{grid_id:14s} {disp:14s} {n//1024:4d} KB size={png_size(dest)}")

    # ---- map minimaps + exact Riot/Valorant-API calibration ----
    maps = fetch_json("https://valorant-api.com/v1/maps?language=en-US")["data"]
    by_name = {m["displayName"].lower(): m for m in maps if m.get("displayName")}
    print("\n--- minimaps ---")
    calib = {}
    for slug in MAPS_13:
        m = by_name.get(slug)
        if not m:
            print(f"MISSING map entry {slug}")
            continue
        url = m.get("displayIcon") or m.get("map")
        dest = OUT / "maps" / f"{slug}.png"
        if url:
            n = download(url, dest)
            print(f"{slug:10s} {n//1024:4d} KB size={png_size(dest)} calib=({m.get('xMultiplier')},{m.get('yMultiplier')},{m.get('xScalarToAdd')},{m.get('yScalarToAdd')})")
        else:
            print(f"{slug:10s} NO minimap image from API (schematic fallback)")
        labels, callouts = _extract_map_labels(dest if url else None, m)
        # Official Riot Unreal-world -> minimap UV conversion (note y->u, x->v swap):
        #   u = game_y * xMultiplier + xScalarToAdd
        #   v = game_x * yMultiplier + yScalarToAdd
        calib[slug] = {
            "file": f"{slug}.png" if url else None,
            "xMultiplier": m.get("xMultiplier"),
            "yMultiplier": m.get("yMultiplier"),
            "xScalarToAdd": m.get("xScalarToAdd"),
            "yScalarToAdd": m.get("yScalarToAdd"),
            "labels": labels,
            "callouts": callouts,
        }
    (OUT / "maps").mkdir(parents=True, exist_ok=True)
    (OUT / "maps" / "maps.json").write_text(json.dumps(calib, indent=2), encoding="utf-8")
    print("\nwrote", OUT / "maps" / "maps.json")

    # ---- favicon (generated, original) ----
    fav = OUT / "favicon.svg"
    fav.parent.mkdir(parents=True, exist_ok=True)
    fav.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<path d="M6 0h44l14 14v50H0z" fill="#ff4655"/>'
        '<text x="30" y="43" font-family="Arial Narrow,Arial" font-size="26" font-weight="700" '
        'fill="#fff" text-anchor="middle">C9</text></svg>',
        encoding="utf-8",
    )
    print("wrote", fav)


if __name__ == "__main__":
    main()
