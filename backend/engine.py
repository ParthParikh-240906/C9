"""Utility Placement engine: index loading, single-pass extraction, aggregation.

Complexity notes (the hackathon requirement):
- Extraction is ONE streaming pass per file: O(n) in envelopes/casts, O(1) hash
  joins against pre-loaded roster/game indexes. Nothing loads a whole series
  into memory (a feed decompresses to up to ~1 GB).
- Aggregation works over the per-series cache, so repeat queries avoid the
  corpus entirely: O(k log k)-ish in the filtered cast count k (DBSCAN uses a
  spatial grid index instead of O(k^2) all-pairs).
"""
import bisect
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    import zstandard as zstd  # type: ignore

from . import geometry
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
TAXONOMY_PATH = Path(__file__).parent / "taxonomy.json"
GRID_COLS, GRID_ROWS = 48, 48  # square heat grid matching 1024x1024 1:1 minimaps
DBSCAN_EPS_CM = 400.0          # ~4 m: absorbs placement-range offset, splits distinct setups
DBSCAN_MIN_SAMPLES = 3
TOXIC_SCREEN_MIN_DOT = 0.90    # ~25.8 deg: separates distinct walls cast from the same spot


def load_include_set():
    return set(json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))["include"])


def default_data_dir():
    import os
    env = os.environ.get("STL_DATA_DIR")
    if env:
        return Path(env).expanduser()
    local = ROOT / "Data"
    if local.is_dir():
        return local
    return ROOT.parent / "stl-hackathon-2026-grid-starter"


def resolve_data_dir(payload_path=None):
    if payload_path:
        p = Path(payload_path).expanduser()
        if p.is_dir():
            return p
    return default_data_dir()


def read_jsonl_zst(path):
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def _parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# --------------------------------------------------------------------------
# Index loading (series.csv + meta tables). Cached per data dir.
# --------------------------------------------------------------------------
_index_cache = {}


def _mtime(p):
    try:
        return p.stat().st_mtime
    except OSError:
        return 0


def load_index(data_dir):
    data_dir = Path(data_dir)
    key = str(data_dir)
    sig = (
        _mtime(data_dir / "val" / "series.csv"),
        _mtime(data_dir / "meta" / "games.csv"),
        _mtime(data_dir / "meta" / "rosters.csv"),
        _mtime(data_dir / "meta" / "teams.csv"),
        _mtime(data_dir / "meta" / "players.csv"),
    )
    cached = _index_cache.get(key)
    if cached and cached[0] == sig:
        return cached[1]

    series_by_id = {}
    with open(data_dir / "val" / "series.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            series_by_id[r["series_id"]] = r

    valid_games = {}          # game_id -> row (valid sessions only)
    games_by_series = defaultdict(list)
    with open(data_dir / "meta" / "games.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("title") and r["title"] != "val":
                continue
            if r.get("session_valid") not in (None, "True", "true", "1"):
                continue
            valid_games[r["game_id"]] = r
            games_by_series[r["series_id"]].append(r)

    rosters = {}              # (game_id, player_id) -> row
    comp_agents = defaultdict(set)  # (game_id, team_id) -> {agent names} (team comp that game)
    with open(data_dir / "meta" / "rosters.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("title") and r["title"] != "val":
                continue
            rosters[(r["game_id"], r["player_id"])] = r
            if r.get("character_name"):
                comp_agents[(r["game_id"], r["team_id"])].add(r["character_name"])

    teams = []
    with open(data_dir / "meta" / "teams.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("title") or r["title"] == "val":
                teams.append(r)

    players = {}
    with open(data_dir / "meta" / "players.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("title") or r["title"] == "val":
                players[r["player_id"]] = r["name"]

    index = {
        "series_by_id": series_by_id,
        "valid_games": valid_games,
        "games_by_series": dict(games_by_series),
        "rosters": rosters,
        "comps": {k: tuple(sorted(v)) for k, v in comp_agents.items()},
        "teams": teams,
        "players": players,
    }
    _index_cache[key] = (sig, index)
    return index


def _norm_team_name(s):
    import re
    # broadcast names carry suffixes like "LOUD (1)"; strip a trailing "(n)"
    return re.sub(r"\s*\(\d+\)\s*$", "", (s or "").strip().lower())


def resolve_team_ids(index, team_name):
    """Resolve a display name (incl. former names) to team IDs."""
    if not team_name:
        return set()
    want = _norm_team_name(team_name)
    out = set()
    for t in index["teams"]:
        names = [t.get("name", "")]
        for extra in (t.get("other_names") or "").split(";"):
            if extra.strip():
                names.append(extra.strip())
        if any(_norm_team_name(n) == want for n in names):
            out.add(t["team_id"])
    # NOTE: no substring fallback — "loud" would otherwise match "Cloud9".
    return out


def team_name_for_id(index, team_id):
    for t in index["teams"]:
        if t["team_id"] == team_id:
            return t.get("name") or team_id
    return team_id


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _shift_months(dt, delta):
    import calendar
    m = dt.month - 1 + delta
    y = dt.year + m // 12
    m = m % 12 + 1
    d = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=d)


def patch_matches(want, patch):
    if not want or want == "all":
        return True
    want = want.strip()
    if want.endswith(".x"):  # e.g. 13.x as a prefix window (scout page era labels aside)
        return patch.startswith(want[:-1])
    return patch == want


def event_matches(label, event_name):
    if not label or label.lower() == "all":
        return True
    label = label.strip()
    if "VCT Americas" in label:
        return event_name.startswith("VCT Americas")
    if "Masters" in label:
        return "Masters" in event_name
    if "Championship" in label:
        return "Championship" in event_name
    if label.startswith("Game Changers"):
        region = label[len("Game Changers"):].strip()
        return event_name.startswith(f"Game Changers {region}") if region else True
    return label.lower() in event_name.lower()


# --------------------------------------------------------------------------
# Extraction (per series, single-pass streaming)
# --------------------------------------------------------------------------
def _game_id_of_event(e, current_game):
    state = e.get("seriesState") or {}
    games = state.get("games") or []
    if games:
        return games[-1].get("id") or current_game
    return current_game


def extract_series(store, index, data_dir, series_id, include_set):
    series = index["series_by_id"].get(series_id)
    if not series:
        return {"series_id": series_id, "casts": 0, "skipped": "unknown series"}
    supp_rel = (series.get("ability_supplement") or "").strip()
    if not supp_rel:
        store.save_series(series_id, [], [], {}, datetime.now(timezone.utc).isoformat())
        return {"series_id": series_id, "casts": 0, "skipped": "no supplement"}

    valid_games = index["games_by_series"].get(series_id, [])
    valid_ids = {g["game_id"] for g in valid_games}
    game_meta = {g["game_id"]: g for g in valid_games}

    # --- pass 1: GRID feed (small derived structures only) ---
    # Fast substring pre-filter skips ~95% of envelopes before JSON decoding, and
    # merging full-state games by ID preserves session 1 in two-session files.
    full_games = {}                   # game_id -> latest full game dict
    freeze_ends = defaultdict(list)   # game_id -> [timestamps in order]
    current_game = None
    feed_path = data_dir / (series.get("file") or f"val/events_{series_id}_grid.jsonl.zst")
    with zstd.open(feed_path, "rt", encoding="utf-8") as f:
        for line in f:
            has_full = ('"includesFullState":true' in line or '"includesFullState": true' in line)
            has_freeze = ("round-ended-freezetime" in line)
            if not has_full and not has_freeze:
                continue
            env = json.loads(line)
            for e in env.get("events", []):
                if e.get("includesFullState") and e.get("seriesState"):
                    for g in (e["seriesState"].get("games") or []):
                        if g.get("id"):
                            full_games[g["id"]] = g
                current_game = _game_id_of_event(e, current_game)
                if e.get("type") == "round-ended-freezetime" and current_game:
                    freeze_ends[current_game].append(env.get("occurredAt"))

    maps = {}
    rounds_rows = []
    seg_team_side = {}   # game_id -> round_no -> team_id -> side (halves swap!)
    game_segments = {}   # game_id -> list of segment dicts sorted by sequenceNumber
    for gid, game in full_games.items():
        mp = game.get("map") or {}
        bounds = mp.get("bounds") or {}
        if mp.get("name") and bounds.get("min") and bounds.get("max"):
            maps[mp["name"]] = {
                "min_x": bounds["min"]["x"], "min_y": bounds["min"]["y"],
                "max_x": bounds["max"]["x"], "max_y": bounds["max"]["y"],
            }
        segs = []
        for seg in game.get("segments") or []:
            if seg.get("type") != "round":
                continue
            segs.append(seg)
            meta = game_meta.get(gid)
            if not meta:
                continue
            round_no = seg.get("sequenceNumber")
            seg_team_side.setdefault(gid, {})[round_no] = {
                t["id"]: t["side"] for t in (seg.get("teams") or []) if t.get("id") and t.get("side")
            }
            for t in seg.get("teams") or []:
                if t.get("id") and t.get("side"):
                    rounds_rows.append((
                        gid, series_id, round_no, t["id"], t["side"],
                        meta["map"], meta.get("patch", ""), series.get("event", ""),
                        series.get("scheduled_start", ""),
                    ))
        segs.sort(key=lambda s: s.get("sequenceNumber") or 0)
        game_segments[gid] = segs

    # per-game segment start lookup (string compare works for uniform ISO-Z timestamps)
    seg_starts = {
        gid: [s.get("startedAt") or "" for s in segs] for gid, segs in game_segments.items()
    }

    def locate(gid, occurred_at):
        """Return (round_no, t_sec) for a cast, or (None, None)."""
        segs = game_segments.get(gid)
        if not segs:
            return None, None
        starts = seg_starts[gid]
        idx = bisect.bisect_right(starts, occurred_at) - 1
        if idx < 0:
            idx = 0
        seg = segs[idx]
        round_no = seg.get("sequenceNumber") or (idx + 1)
        t_sec = None
        base = None
        ends = freeze_ends.get(gid) or []
        if idx < len(ends) and ends[idx]:
            base = ends[idx]
        elif seg.get("startedAt"):
            base = seg["startedAt"]
        if base and occurred_at:
            try:
                # Negative t_sec = cast during buy/freeze (pre-barrier-drop) —
                # normal for setup utility deployment, not an error.
                t_sec = round(_parse_ts(occurred_at) - _parse_ts(base), 3)
            except Exception:
                t_sec = None
        return round_no, t_sec

    # --- pass 2: supplement casts ---
    casts = []
    skipped_no_roster = 0
    supp_path = data_dir / supp_rel
    for c in read_jsonl_zst(supp_path):
        if c.get("ability") not in include_set:
            continue
        if not c.get("in_grid"):
            continue
        gid = c.get("game_id")
        if gid not in valid_ids:
            continue
        roster = index["rosters"].get((gid, c.get("player_id")))
        if roster is None:
            skipped_no_roster += 1
            continue
        interp = c.get("interpolated") or {}
        pos = interp.get("position") or {}
        if "x" not in pos or "y" not in pos:
            continue
        vw = interp.get("view") or {}
        vx = float(vw["x"]) if "x" in vw else None
        vy = float(vw["y"]) if "y" in vw else None
        vz = float(vw["z"]) if "z" in vw else None
        round_no, t_sec = locate(gid, c.get("occurred_at") or "")
        if round_no is None:
            continue
        meta = game_meta[gid]
        # Side from the round segment (teams swap at halftime); roster side is the
        # game's starting side only, so it must not be used for 2nd-half casts.
        cast_side = (
            (seg_team_side.get(gid, {}).get(round_no, {}) or {}).get(roster.get("team_id"))
            or roster.get("side")
        )
        casts.append((
            series_id, gid, round_no, t_sec, c.get("occurred_at"),
            roster.get("team_id"), c.get("player_id"), roster.get("player_name"),
            roster.get("character_name"), c.get("ability"),
            meta.get("map"), meta.get("patch", ""), series.get("event", ""),
            series.get("scheduled_start", ""), cast_side,
            float(pos["x"]), float(pos["y"]), float(pos.get("z", 0.0)),
            vx, vy, vz, c.get("quality") or "",
        ))

    store.save_series(series_id, casts, rounds_rows, maps, datetime.now(timezone.utc).isoformat())
    return {"series_id": series_id, "casts": len(casts), "skipped_no_roster": skipped_no_roster}


def ensure_ingested(store, index, data_dir, series_ids, include_set):
    extracted = []
    for sid in series_ids:
        if not store.is_ingested(sid):
            extracted.append(extract_series(store, index, data_dir, sid, include_set))
    return extracted


# --------------------------------------------------------------------------
# Clustering (grid-indexed DBSCAN over placement coords, optional direction)
# --------------------------------------------------------------------------
def dbscan(points, eps=DBSCAN_EPS_CM, min_samples=DBSCAN_MIN_SAMPLES, min_dir_dot=None):
    """Spatial DBSCAN over `(x, y)` or `(x, y, dx, dy)` points in cm.

    When `min_dir_dot` is set (e.g. for Viper Toxic Screen), two points are only
    neighbors if their unit horizontal directions also agree (`dot >= min_dir_dot`),
    so two distinct walls thrown from the same spot stay separate setups.
    """
    n = len(points)
    labels = [-1] * n          # -1 unvisited/noise, >=0 cluster id
    grid = defaultdict(list)
    for i, pt in enumerate(points):
        x, y = pt[0], pt[1]
        grid[(int(x // eps), int(y // eps))].append(i)

    def neighbors(i):
        pt = points[i]
        x, y = pt[0], pt[1]
        has_dir = (min_dir_dot is not None and len(pt) >= 4 and (pt[2] or pt[3]))
        dx1 = pt[2] if has_dir else 0.0
        dy1 = pt[3] if has_dir else 0.0
        cx, cy = int(x // eps), int(y // eps)
        out = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in grid.get((cx + dx, cy + dy), []):
                    pj = points[j]
                    if (pj[0] - x) ** 2 + (pj[1] - y) ** 2 <= eps * eps:
                        if has_dir and (pj[2] or pj[3]):
                            if (dx1 * pj[2] + dy1 * pj[3]) < min_dir_dot:
                                continue
                        out.append(j)
        return out

    cid = 0
    for i in range(n):
        if labels[i] != -1:
            continue
        nbrs = neighbors(i)
        if len(nbrs) < min_samples:
            continue  # noise for now; may be claimed later by a cluster
        labels[i] = cid
        stack = list(nbrs)
        while stack:
            j = stack.pop()
            if labels[j] == -1:
                labels[j] = cid
                jn = neighbors(j)
                if len(jn) >= min_samples:
                    stack.extend(jn)
            # points already claimed by another cluster keep their label
        cid += 1
    return labels


# --------------------------------------------------------------------------
# Aggregation for /api/utility
# --------------------------------------------------------------------------
def aggregate_utility(store, index, data_dir, payload):
    include_set = load_include_set()
    team_name = (payload.get("team") or "").strip()
    map_name = (payload.get("map") or "").strip().lower()
    if not team_name:
        raise ValueError("team is required")
    if not map_name or map_name == "all":
        raise ValueError("map is required — pick one map to plot")
    team_ids = resolve_team_ids(index, team_name)
    if not team_ids:
        raise ValueError(f"unknown team: {team_name}")

    side_raw = (payload.get("side") or "").strip().lower()
    side = {"defence": "defender", "defense": "defender", "defender": "defender",
            "attack": "attacker", "attacker": "attacker"}.get(side_raw)  # None = both
    ability = (payload.get("ability") or "").strip() or "all"
    agent = (payload.get("agent") or "").strip().lower() or "all"
    player = (payload.get("player") or "").strip() or "all"
    patch = (payload.get("patch") or "").strip() or "all"
    event_label = (payload.get("event") or "").strip() or "all"
    min_rounds = int(payload.get("minRounds") or 0)

    range_label = (payload.get("range") or "").strip()
    quality_ok_only = payload.get("qualityOkOnly", True)

    # candidate games via meta games (team + map + patch + event), then date range
    cand_games = []
    for gid, g in index["valid_games"].items():
        if g["map"].lower() != map_name:
            continue
        if g["team1_id"] not in team_ids and g["team2_id"] not in team_ids:
            continue
        if not patch_matches(patch, g.get("patch", "")):
            continue
        srow = index["series_by_id"].get(g["series_id"], {})
        if not event_matches(event_label, srow.get("event", "")):
            continue
        cand_games.append(g)

    # Date range is wall-clock: "Last N months" = games started on/after
    # (today - N months), using each game's actual start time. An empty result
    # is correct output when no games fall in the window.
    range_ref = None
    range_cutoff = None
    if cand_games and range_label and "all data" not in range_label.lower():
        def _game_dt(g):
            srow = index["series_by_id"].get(g["series_id"], {})
            return _parse_dt(g.get("started_at") or srow.get("scheduled_start") or "")
        low = range_label.lower()
        import re as _re
        m = _re.search(r"last\s+(\d+)\s+month", low)
        if m:
            today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            cutoff_dt = _shift_months(today, -int(m.group(1)))
            range_ref = today.isoformat()
            range_cutoff = cutoff_dt.isoformat()
            cand_games = [g for g in cand_games
                          if (d := _game_dt(g)) is not None and d >= cutoff_dt]
        elif "current patch" in low:
            dated = [(d, g) for g in cand_games if (d := _game_dt(g)) is not None]
            if dated:
                _ref_dt, ref_game = max(dated, key=lambda kv: kv[0])
                range_ref = _ref_dt.isoformat()
                latest_patch = ref_game.get("patch", "")
                range_cutoff = f"patch {latest_patch}" if latest_patch else None
                if latest_patch and patch in ("", "all"):
                    cand_games = [g for g in cand_games if g.get("patch", "") == latest_patch]

    cand_game_ids = [g["game_id"] for g in cand_games]
    cand_series = sorted({g["series_id"] for g in cand_games})
    extracted_now = ensure_ingested(store, index, data_dir, cand_series, include_set)

    if not cand_series:
        # Truthful empty result (e.g. date window contains no games for this team+map).
        return {
            "ok": True,
            "demo": False,
            "insight": (
                f"No matches for {team_name} on {map_name.capitalize()} in the selected window"
                + (f" ({range_label}, from {range_cutoff[:10]})" if range_cutoff and not str(range_cutoff).startswith("patch") else "")
                + " — widen the date range or filters."
            ),
            "antiStrat": "",
            "evidence": {
                "matches": 0, "rounds": 0, "casts": 0, "setups": 0, "topZonePct": 0,
                "map": map_name, "side": side if side else "both halves",
                "range": range_label, "rangeReference": range_ref, "rangeCutoff": range_cutoff,
                "teamIds": sorted(team_ids), "candidateSeries": 0, "extractedNow": 0,
            },
            "bounds": {"minX": 0, "minY": 0, "maxX": 0, "maxY": 0},
            "calibrated": bool(geometry.get_map_calib(map_name)),
            "aspect": [1, 1],
            "mapLabels": geometry.get_map_labels(map_name),
            "grid": {"cols": GRID_COLS, "rows": GRID_ROWS,
                     "values": [[0] * GRID_COLS for _ in range(GRID_ROWS)]},
            "setups": [], "allSetups": [], "matches": [], "points": [],
        }

    placeholders = ",".join("?" * len(cand_series))
    team_ph = ",".join("?" * len(team_ids))
    base_params = list(cand_series) + sorted(team_ids)

    where = f"series_id IN ({placeholders}) AND team_id IN ({team_ph}) AND lower(map) = ?"
    params = base_params + [map_name]
    game_ph = ""
    if cand_game_ids and len(cand_game_ids) <= 900:
        game_ph = f" AND game_id IN ({','.join('?' * len(cand_game_ids))})"
        where += game_ph
        params.extend(cand_game_ids)
    if side:
        where += " AND side = ?"
        params.append(side)
    if ability != "all":
        where += " AND ability = ?"
        params.append(ability)
    else:
        where += " AND ability IN (%s)" % ",".join("?" * len(include_set))
        params.extend(sorted(include_set))
    if agent != "all":
        where += " AND lower(agent) = ?"
        params.append(agent)
    if player != "all":
        where += " AND player_name = ?"
        params.append(player)
    if quality_ok_only is not False:
        where += " AND quality = 'ok'"

    rows = store.query(
        f"SELECT * FROM casts WHERE {where} ORDER BY occurred_at", params
    )

    # denominator: rounds played by this team on this map+side within candidate series
    rwhere = f"series_id IN ({placeholders}) AND team_id IN ({team_ph}) AND lower(map) = ?"
    rparams = base_params + [map_name]
    if game_ph:
        rwhere += game_ph
        rparams.extend(cand_game_ids)
    if side:
        rwhere += " AND side = ?"
        rparams.append(side)
    total_rounds = store.query(
        f"SELECT COUNT(DISTINCT game_id || ':' || round_no) AS n FROM rounds WHERE {rwhere}",
        rparams,
    )[0]["n"]

    brow = store.query("SELECT * FROM maps WHERE lower(map) = ?", [map_name])
    calib = geometry.get_map_calib(map_name)
    if brow:
        b = brow[0]
        min_x, min_y, max_x, max_y = b["min_x"], b["min_y"], b["max_x"], b["max_y"]
        fallback_bounds = (min_x, min_y, max_x, max_y)
    elif calib:
        min_x = min_y = max_x = max_y = 0.0
        fallback_bounds = None
    else:
        raise ValueError(f"no map calibration or bounds known for {map_name} yet — ingest one series on it first")

    # Compute exact aligned minimap tactical shape for every cast
    uv_per_cm = geometry.cm_to_uv(map_name, 1.0) or (1.0 / 13000.0)
    shapes = [
        geometry.compute_ability_shape(
            map_name, r["ability"], r["x"], r["y"],
            r["vx"], r["vy"], r["vz"],
            fallback_bounds=fallback_bounds,
        )
        for r in rows
    ]

    # Cluster per ability so every Setup card corresponds cleanly to one concrete
    # ability setup (e.g. Cypher Trapwire across C Long vs Viper Toxic Screen across A)
    # and carries one crisp representative tactical shape.
    by_ability = defaultdict(list)
    for i, r in enumerate(rows):
        by_ability[r["ability"]].append(i)

    setups = []
    cast_setup_id = [None] * len(rows)
    next_setup_id = 1

    for ab, ab_idxs in sorted(by_ability.items()):
        # Cluster wall-snapped traps on reconstructed placement midpoint (in cm) so
        # casts from opposite sides of the same doorway unify into one setup;
        # cluster Toxic Screen on caster (x, y) + wall direction so distinct walls
        # cast from the same corner remain separate setups.
        if ab == "toxic-screen":
            pts_for_db = [
                (rows[i]["x"], rows[i]["y"], shapes[i].get("du", 0.0), shapes[i].get("dv", 0.0))
                for i in ab_idxs
            ]
            ab_labels = dbscan(
                pts_for_db, eps=DBSCAN_EPS_CM, min_samples=DBSCAN_MIN_SAMPLES,
                min_dir_dot=TOXIC_SCREEN_MIN_DOT,
            )
        else:
            pts_for_db = [
                (shapes[i]["u"] / uv_per_cm, shapes[i]["v"] / uv_per_cm)
                for i in ab_idxs
            ]
            ab_labels = dbscan(pts_for_db, eps=DBSCAN_EPS_CM, min_samples=DBSCAN_MIN_SAMPLES)

        ab_clusters = defaultdict(list)
        for local_i, lab in enumerate(ab_labels):
            if lab >= 0:
                ab_clusters[lab].append(ab_idxs[local_i])

        for _lab, idxs in ab_clusters.items():
            sid = next_setup_id
            next_setup_id += 1
            for i in idxs:
                cast_setup_id[i] = sid
            c_rows = [rows[i] for i in idxs]
            c_shapes = [shapes[i] for i in idxs]
            rep = geometry.representative_shape(
                map_name, ab, c_rows, c_shapes, fallback_bounds=fallback_bounds,
            )
            cx_u = rep["u"] if rep else sum(shapes[i]["u"] for i in idxs) / len(idxs)
            cy_v = rep["v"] if rep else sum(shapes[i]["v"] for i in idxs) / len(idxs)
            zone_name = geometry.nearest_callout(map_name, cx_u, cy_v) or ""
            rounds_hit = len({(rows[i]["game_id"], rows[i]["round_no"]) for i in idxs})
            pct = round(100.0 * rounds_hit / total_rounds, 1) if total_rounds else 0.0
            players = Counter(rows[i]["player_name"] for i in idxs)
            seen, examples = set(), []
            for i in sorted(idxs, key=lambda idx: rows[idx]["occurred_at"] or ""):
                key = (rows[i]["series_id"], rows[i]["game_id"], rows[i]["round_no"])
                if key in seen:
                    continue
                seen.add(key)
                examples.append({
                    "seriesId": rows[i]["series_id"], "gameId": rows[i]["game_id"],
                    "round": rows[i]["round_no"], "at": rows[i]["occurred_at"],
                    "player": rows[i]["player_name"],
                })
                if len(examples) >= 5:
                    break
            setups.append({
                "id": sid, "ability": ab, "zoneName": zone_name,
                "cx": round(cx_u, 4), "cy": round(cy_v, 4),
                "pct": pct, "roundsHit": rounds_hit, "roundsTotal": total_rounds,
                "casts": len(idxs),
                "players": [{"name": n, "casts": c} for n, c in players.most_common()],
                "examples": examples,
                "shape": rep,
            })

    setups.sort(key=lambda s: (-s["pct"], -s["casts"], s["ability"]))
    for rank, s in enumerate(setups, 1):
        s["rank"] = rank

    passing = [s for s in setups if s["roundsHit"] >= min_rounds]
    shown = (passing if passing else setups)[:5]

    # square heat grid (counts per cell, exact minimap UV space)
    grid = [[0] * GRID_COLS for _ in range(GRID_ROWS)]
    for s in shapes:
        u, v = s["u"], s["v"]
        gx = min(GRID_COLS - 1, max(0, int(u * GRID_COLS)))
        gy = min(GRID_ROWS - 1, max(0, int(v * GRID_ROWS)))
        grid[gy][gx] += 1

    matches = len({r["series_id"] for r in rows})
    ability_label = ability if ability != "all" else "placeable utility"
    side_label = side if side else "both halves"
    top = shown[0] if shown else None

    if top:
        zone_bit = f" ({top['zoneName']})" if top.get("zoneName") else ""
        top_ab = top.get("ability") or ability_label
        insight = (
            f"{team_name} deployed {top_ab} most often in Strategy #{top['rank']}{zone_bit} "
            f"on {map_name.capitalize()} ({side_label}) — present in {top['pct']}% of rounds "
            f"({top['roundsHit']}/{total_rounds} rounds, {matches} matches)."
        )
        anti = (
            f"Suggested response (coach-editable): clear Strategy #{top['rank']}{zone_bit} ({top_ab}) "
            f"with info utility before committing — {team_name} re-uses this deployment zone in "
            f"{top['pct']}% of {side_label} rounds on {map_name}. "
            f"Default pressure elsewhere first, then take the setup with a double-entry; keep a flash/recon charge for the re-clear."
        )
    else:
        insight = (
            f"No repeated {ability_label} strategies found for {team_name} on {map_name.capitalize()} "
            f"({side_label}) across {total_rounds} rounds — casts are diffuse or sample is small."
        )
        anti = "No dominant strategy to punish — expect reactive/set-round utility; play for info before executing."

    # per-match summary for the in-result match filter (comp per game from rosters)
    _team_names = {t_["team_id"]: t_.get("name", t_["team_id"]) for t_ in index["teams"]}
    _match_map = {}
    for r in rows:
        _k = (r["game_id"], r["team_id"])
        _e = _match_map.setdefault(_k, {"seriesId": r["series_id"], "casts": 0, "rounds": set()})
        _e["casts"] += 1
        _e["rounds"].add(r["round_no"])
    matches_summary = []
    for (_gid, _tid), _e in _match_map.items():
        _grow = index["valid_games"].get(_gid, {})
        _other = _grow.get("team2_id") if _grow.get("team1_id") == _tid else _grow.get("team1_id")
        _srow = index["series_by_id"].get(_e["seriesId"], {})
        matches_summary.append({
            "gameId": _gid, "seriesId": _e["seriesId"],
            "scheduledStart": _srow.get("scheduled_start", ""),
            "event": _srow.get("event", ""),
            "opponent": _team_names.get(_other, _other or ""),
            "comp": list(index["comps"].get((_gid, _tid), ())),
            "casts": _e["casts"], "roundsHit": len(_e["rounds"]),
        })
    matches_summary.sort(key=lambda m: m["scheduledStart"], reverse=True)

    return {
        "ok": True,
        "demo": False,
        "insight": insight,
        "antiStrat": anti,
        "evidence": {
            "matches": matches, "rounds": total_rounds, "casts": len(rows),
            "topZonePct": top["pct"] if top else 0,
            "map": map_name, "side": side_label,
            "range": range_label, "rangeReference": range_ref, "rangeCutoff": range_cutoff,
            "teamIds": sorted(team_ids), "candidateSeries": len(cand_series),
            "extractedNow": len(extracted_now),
        },
        "bounds": {"minX": min_x, "minY": min_y, "maxX": max_x, "maxY": max_y},
        "calibrated": bool(calib),
        "aspect": [1, 1],
        "mapLabels": geometry.get_map_labels(map_name),
        "grid": {"cols": GRID_COLS, "rows": GRID_ROWS, "values": grid},
        "setups": shown,
        "allSetups": setups,
        "matches": matches_summary,
        # per-cast aligned points + reconstructed tactical shape
        "points": [
            {
                "u": shapes[i]["u"], "v": shapes[i]["v"],
                "casterU": shapes[i].get("casterU", shapes[i]["u"]),
                "casterV": shapes[i].get("casterV", shapes[i]["v"]),
                "x": rows[i]["x"], "y": rows[i]["y"],
                "ability": rows[i]["ability"], "player": rows[i]["player_name"],
                "agent": rows[i]["agent"], "gameId": rows[i]["game_id"],
                "round": rows[i]["round_no"], "seriesId": rows[i]["series_id"],
                "at": rows[i]["occurred_at"], "setupId": cast_setup_id[i],
                "shape": shapes[i],
            }
            for i in range(len(rows))
        ],
    }
