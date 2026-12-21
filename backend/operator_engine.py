"""Operator Tendency & Sniper Profiler engine.

Possession is derived from freeze-end inventory snapshots (no purchase
events exist in the GRID feed; freeze-start inventory is stale carry-over
from the previous round). Weapon prices corroborate: a held Operator must
account for >= 4,700 credits of the holder's loadout value, an Odin >= 3,200
(credits = in-match currency; prices verified against the official wiki /
Dot Esports tables, unchanged at patch 13.10). Inventory presence is the
primary evidence — a >= cost loadout alone (e.g. rifle + armor + abilities)
never invents possession.

Extraction is one streaming pass over the GRID feed + one over the ability
supplement per series (O(n), substring pre-filter before JSON decode),
cached per series in work/operator_cache.sqlite3. Aggregation reuses the
Utility engine's index/DBSCAN/geometry helpers.
"""
import bisect
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    import zstandard as zstd  # type: ignore

from . import engine, geometry

# Credits (in-match currency) per weapon — verified via web search
# (wiki.playvalorant.com/en-us/Credits, Dot Esports / Mobalytics price tables;
# patch 13.10 left all prices unchanged). Operator 4,700, Odin 3,200.
WEAPON_COSTS = {"operator": 4700, "odin": 3200}
WEAPON_LABELS = {"operator": "Operator", "odin": "Odin", "both": "Operator/Odin"}
WEAPONS = tuple(WEAPON_COSTS)


def weapon_list(raw):
    """Frontend weapon value -> concrete weapon ids ('both' -> [operator, odin])."""
    w = (raw or "operator").strip().lower()
    if w == "both":
        return ["operator", "odin"], "both"
    if w not in WEAPONS:
        w = "operator"
    return [w], w


def circular_mean_dir(dirs):
    """Unit circular mean of (du, dv) vectors, or None if none/degenerate."""
    sx = sum(d[0] for d in dirs if d)
    sy = sum(d[1] for d in dirs if d)
    mag = math.hypot(sx, sy)
    if mag < 1e-9:
        return None
    return (sx / mag, sy / mag)


def direction_toward(u, v, tu, tv):
    """Unit vector from (u,v) toward (tu,tv), or None if coincident."""
    du, dv = tu - u, tv - v
    mag = math.hypot(du, dv)
    if mag < 1e-9:
        return None
    return (du / mag, dv / mag)

GRID_COLS, GRID_ROWS = 48, 48
BUCKETS = {"0-20": (0.0, 20.0), "20-40": (20.0, 40.0), "40+": (40.0, None)}
# Team-loadout eco bands (credits, summed over 5 players at freeze-end).
ECO_FULL_MIN = 18000
ECO_FORCE_MIN = 10000

SOURCE_PRIORITY = {
    "full_freeze_end": 0, "supplement": 1, "full": 2,
    "partial_actor": 3, "partial_target": 3,
}

_MARKERS = (
    '"includesFullState":true', '"includesFullState": true',
    "round-ended-freezetime", "player-used-ability", "player-killed-player",
    "player-damaged-player", "player-selfdamaged-player",
    "player-completed-plantBomb", "player-pickedUp-item", "player-dropped-item",
)


def _parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested in backend/test_operator.py)
# ---------------------------------------------------------------------------
def inventory_ids(items):
    """Item ids from an inventory `items` list (dicts or raw strings)."""
    out = []
    for it in items or []:
        if isinstance(it, dict):
            if it.get("id"):
                out.append(str(it["id"]).lower())
        elif it:
            out.append(str(it).lower())
    return out


def weapons_held(items, loadout_value):
    """Weapons present in inventory -> {weapon: cost_ok}.

    Inventory presence is primary. `cost_ok` corroborates via credits: the
    holder's loadoutValue must cover the weapon's price (Operator 4,700 /
    Odin 3,200). A loadout >= cost without the item in inventory is NOT
    possession (rifle+armor+abilities also exceeds 4,700).
    """
    ids = set(inventory_ids(items))
    lv = loadout_value or 0
    return {w: lv >= WEAPON_COSTS[w] for w in WEAPONS if w in ids}


def bucket_of(t_sec):
    """Round-time bucket label for t seconds after freeze-end, or None."""
    if t_sec is None or t_sec < 0:
        return None
    if t_sec < 20:
        return "0-20"
    if t_sec < 40:
        return "20-40"
    return "40+"


def eco_band(team_loadout):
    if team_loadout is None:
        return "unknown"
    if team_loadout >= ECO_FULL_MIN:
        return "full"
    if team_loadout >= ECO_FORCE_MIN:
        return "force"
    return "eco"


def normalize_side(raw):
    s = (raw or "").strip().lower()
    return {"defence": "defender", "defense": "defender", "defender": "defender",
            "attack": "attacker", "attacker": "attacker"}.get(s)


def normalize_eco(raw):
    """Frontend eco label -> band key, or None for all."""
    s = (raw or "").strip().lower()
    if "full" in s and "only" in s or s.startswith("full"):
        return "full"
    if "force" in s:
        return "force"
    if "eco" in s or "half" in s:
        return "eco"
    return None


def patch_window_matches(want, patch):
    """Patch filter: '', 'all', exact '13.05', prefix '13.x', range '12.x-13.x'."""
    if not want or want == "all":
        return True
    want = want.strip()
    m = re.match(r"^(\d+)\.x\s*[-–—]\s*(\d+)\.x$", want)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        pmaj = re.match(r"^(\d+)\.", patch or "")
        return bool(pmaj) and lo <= int(pmaj.group(1)) <= hi
    if want.endswith(".x"):
        return (patch or "").startswith(want[:-1])
    return patch == want


def normalize_patch_label(raw):
    """Tolerate legacy prose labels ('Current patch (13.x)') -> window token."""
    if not raw or str(raw).strip().lower() in ("", "all", "all patches"):
        return "all"
    s = str(raw)
    m = re.search(r"(\d+\.x\s*[-–—]\s*\d+\.x|\d+\.x|\d+\.\d+)", s)
    if m:
        return m.group(1).replace("–", "-").replace("—", "-").replace(" ", "")
    return "all"


def representative(samples, bucket):
    """Earliest sample inside `bucket`; source priority breaks exact ties."""
    lo, hi = BUCKETS[bucket]
    best = None
    best_key = None
    for s in samples:
        t = s.get("t_sec")
        if t is None or t < lo or (hi is not None and t >= hi):
            continue
        key = (t, SOURCE_PRIORITY.get(str(s.get("source", "")).split(":")[0], 9),
               s.get("x", 0), s.get("y", 0))
        if best_key is None or key < best_key:
            best_key, best = key, s
    return best


def spawn_projection(u, v, own, enemy):
    """0 at own spawn -> 1 at enemy spawn along the spawn axis (UV space)."""
    (ou, ov), (eu, ev) = own, enemy
    du, dv = eu - ou, ev - ov
    denom = du * du + dv * dv
    if denom <= 0:
        return 0.0
    return ((u - ou) * du + (v - ov) * dv) / denom


def _duration_sec(d):
    if not d:
        return None
    m = re.search(r"PT(?:(\d+)M)?(?:([\d.]+)S)?", str(d))
    if not m:
        return None
    mins = int(m.group(1) or 0)
    secs = float(m.group(2) or 0)
    return round(mins * 60 + secs, 3)


# ---------------------------------------------------------------------------
# Extraction (per series, streaming)
# ---------------------------------------------------------------------------
def _char_name(feed_char):
    if isinstance(feed_char, dict):
        return feed_char.get("name") or feed_char.get("id") or ""
    return feed_char or ""


def extract_operator_series(store, index, data_dir, series_id):
    series = index["series_by_id"].get(series_id)
    if not series:
        return {"series_id": series_id, "holder_rounds": 0, "skipped": "unknown series"}
    valid_games = index["games_by_series"].get(series_id, [])
    valid_ids = {g["game_id"] for g in valid_games}
    game_meta = {g["game_id"]: g for g in valid_games}
    if not valid_ids:
        store.save_series(series_id, [], [], [], {}, datetime.now(timezone.utc).isoformat())
        return {"series_id": series_id, "holder_rounds": 0, "skipped": "no valid games"}

    feed_path = data_dir / (series.get("file") or f"val/events_{series_id}_grid.jsonl.zst")

    freeze_ends = defaultdict(list)     # game_id -> [freeze-end timestamps]
    full_games = {}                     # game_id -> latest full game dict
    snapshots = []                      # freeze-end player snapshots (pre-round-mapping)
    raw_samples = {}                    # (gid,pid,at,x,y) -> dict, priority-deduped
    player_info = {}                    # (gid,pid) -> {name, team_id, character}

    def add_sample(gid, pid, at, x, y, source, vx=None, vy=None, vz=None):
        if gid is None or pid is None or at is None or x is None or y is None:
            return
        key = (gid, str(pid), at, round(float(x), 2), round(float(y), 2))
        prio = SOURCE_PRIORITY.get(source.split(":")[0], 9)
        cur = raw_samples.get(key)
        if cur is None or prio < cur["_prio"]:
            raw_samples[key] = {"game_id": gid, "player_id": str(pid), "occurred_at": at,
                                "x": float(x), "y": float(y), "source": source, "_prio": prio,
                                "vx": vx, "vy": vy, "vz": vz}

    def note_player(gid, pid, name=None, team_id=None, character=None):
        if pid is None:
            return
        info = player_info.setdefault((gid, str(pid)), {})
        if name:
            info["name"] = name
        if team_id:
            info["team_id"] = str(team_id)
        if character:
            info["character"] = character

    current_game = None
    with zstd.open(feed_path, "rt", encoding="utf-8") as f:
        for line in f:
            if not any(mk in line for mk in _MARKERS):
                continue
            env = json.loads(line)
            at = env.get("occurredAt")
            for e in env.get("events", []):
                etype = e.get("type")
                ss = e.get("seriesState") or {}
                ss_games = ss.get("games") or []
                # current game: seriesState last game. NOTE partial
                # state.game.id is the per-player fragment id (= player id),
                # NOT the game uuid — never use it as a game_id.
                if ss_games and ss_games[-1].get("id"):
                    current_game = ss_games[-1]["id"]
                eff_game = current_game

                if etype == "round-ended-freezetime" and current_game:
                    freeze_ends[current_game].append(at)

                # full states: merge games; sample positions of current game only
                if e.get("includesFullState") and ss:
                    for g in ss_games:
                        if g.get("id"):
                            full_games[g["id"]] = g
                    cur_game_dict = None
                    for g in ss_games:
                        if g.get("id") == current_game:
                            cur_game_dict = g
                            break
                    if cur_game_dict is None and ss_games:
                        cur_game_dict = ss_games[-1]
                    if cur_game_dict is not None and cur_game_dict.get("id") in valid_ids:
                        gid = cur_game_dict["id"]
                        for tm in cur_game_dict.get("teams") or []:
                            for pl in tm.get("players") or []:
                                pid = pl.get("id")
                                note_player(gid, pid, pl.get("name"), tm.get("id"),
                                            _char_name(pl.get("character")))
                                pos = pl.get("position") or {}
                                if "x" in pos and "y" in pos:
                                    add_sample(gid, pid, at, pos["x"], pos["y"], "full")

                # freeze-end possession snapshot (post-buy truth)
                if etype == "round-ended-freezetime" and current_game in valid_ids:
                    snap_game = None
                    for g in ss_games:
                        if g.get("id") == current_game:
                            snap_game = g
                            break
                    if snap_game is not None:
                        for tm in snap_game.get("teams") or []:
                            for pl in tm.get("players") or []:
                                pid = pl.get("id")
                                note_player(current_game, pid, pl.get("name"), tm.get("id"),
                                            _char_name(pl.get("character")))
                                items = ((pl.get("inventory") or {}).get("items") or [])
                                snapshots.append({
                                    "game_id": current_game, "at": at,
                                    "team_id": str(tm.get("id") or ""), "side": tm.get("side"),
                                    "player_id": str(pid or ""), "name": pl.get("name"),
                                    "character": _char_name(pl.get("character")),
                                    "items": items, "money": pl.get("money"),
                                    "loadout_value": pl.get("loadoutValue"),
                                    "net_worth": pl.get("netWorth"),
                                })

                # partial positions (actor + target)
                for who, src in (("actor", "partial_actor"), ("target", "partial_target")):
                    obj = e.get(who) or {}
                    gm = ((obj.get("state") or {}).get("game") or {})
                    pos = gm.get("position") if isinstance(gm, dict) else None
                    pid = obj.get("id") or (obj.get("state") or {}).get("id")
                    gid = eff_game
                    if pos and isinstance(pos, dict) and "x" in pos and "y" in pos and gid in valid_ids:
                        add_sample(gid, pid, at, pos["x"], pos["y"], src)

    # --- segments from final full games -------------------------------------
    game_segments = {}    # gid -> [seg sorted]
    seg_starts = {}
    seg_facts = {}        # (gid, round_no) -> {team_side, team_won, players{pid: {...}}}
    seg_team_side = {}
    maps = {}
    for gid, game in full_games.items():
        if gid not in valid_ids:
            continue
        mp = game.get("map") or {}
        bounds = mp.get("bounds") or {}
        if mp.get("name") and bounds.get("min") and bounds.get("max"):
            maps[mp["name"]] = {
                "min_x": bounds["min"]["x"], "min_y": bounds["min"]["y"],
                "max_x": bounds["max"]["x"], "max_y": bounds["max"]["y"],
            }
        segs = [s for s in (game.get("segments") or []) if s.get("type") == "round"]
        segs.sort(key=lambda s: s.get("sequenceNumber") or 0)
        game_segments[gid] = segs
        seg_starts[gid] = [s.get("startedAt") or "" for s in segs]
        for s in segs:
            rn = s.get("sequenceNumber")
            facts = {"team_side": {}, "team_won": {}, "players": {}, "duration": _duration_sec(s.get("duration"))}
            for tm in s.get("teams") or []:
                tid = str(tm.get("id") or "")
                if tm.get("side"):
                    facts["team_side"][tid] = tm["side"]
                    seg_team_side.setdefault(gid, {})[rn] = facts["team_side"]
                if tm.get("won") is not None:
                    facts["team_won"][tid] = 1 if tm.get("won") else 0
                for pl in tm.get("players") or []:
                    facts["players"][str(pl.get("id") or "")] = {
                        "weapon_kills": pl.get("weaponKills") or {},
                        "deaths": pl.get("deaths") or 0,
                        "alive": pl.get("alive"),
                        "team_id": tid,
                    }
            seg_facts[(gid, rn)] = facts

    def locate(gid, at):
        segs = game_segments.get(gid)
        if not segs or not at:
            return None, None
        starts = seg_starts[gid]
        idx = bisect.bisect_right(starts, at) - 1
        if idx < 0:
            idx = 0
        seg = segs[idx]
        round_no = seg.get("sequenceNumber") or (idx + 1)
        ends = freeze_ends.get(gid) or []
        base = ends[idx] if idx < len(ends) and ends[idx] else seg.get("startedAt")
        t_sec = None
        if base:
            try:
                t_sec = round(_parse_ts(at) - _parse_ts(base), 3)
            except Exception:
                t_sec = None
        return round_no, t_sec

    # --- supplement pass (any ability cast is a position sample) ----------
    supp_rel = (series.get("ability_supplement") or "").strip()
    if supp_rel:
        supp_path = data_dir / supp_rel
        if supp_path.is_file():
            for c in engine.read_jsonl_zst(supp_path):
                if c.get("quality") != "ok" or not c.get("in_grid"):
                    continue
                gid = c.get("game_id")
                if gid not in valid_ids:
                    continue
                interp = c.get("interpolated") or {}
                pos = interp.get("position") or {}
                if "x" not in pos or "y" not in pos:
                    continue
                view = interp.get("view") or {}
                add_sample(gid, c.get("player_id"), c.get("occurred_at"),
                           pos["x"], pos["y"], "supplement",
                           float(view["x"]) if "x" in view else None,
                           float(view["y"]) if "y" in view else None,
                           float(view["z"]) if "z" in view else None)

    # --- holder rounds + team rounds ----------------------------------------
    # team loadout/money per (game, round, team) from freeze-end snapshots
    team_sums = defaultdict(lambda: {"loadout": 0, "money": 0})
    snap_round = {}  # id(snapshot dict) -> round_no ; keyed by (gid, at, pid)
    for snap in snapshots:
        rn, _t = locate(snap["game_id"], snap["at"])
        snap["_round"] = rn
        if rn is None:
            continue
        key = (snap["game_id"], rn, snap["team_id"])
        team_sums[key]["loadout"] += snap["loadout_value"] or 0
        team_sums[key]["money"] += snap["money"] or 0

    holder_rows = []
    seen_holder = set()
    for snap in snapshots:
        rn = snap.get("_round")
        if rn is None:
            continue
        gid = snap["game_id"]
        held = weapons_held(snap["items"], snap["loadout_value"])
        if not held:
            continue
        meta = game_meta[gid]
        facts = seg_facts.get((gid, rn)) or {"team_side": {}, "team_won": {}, "players": {}, "duration": None}
        side = facts["team_side"].get(snap["team_id"]) or snap["side"]
        roster = index["rosters"].get((gid, snap["player_id"])) or {}
        pf = facts["players"].get(snap["player_id"]) or {}
        wk = pf.get("weapon_kills") or {}
        sums = team_sums.get((gid, rn, snap["team_id"]), {})
        for weapon, cost_ok in held.items():
            hkey = (gid, rn, snap["team_id"], snap["player_id"], weapon)
            if hkey in seen_holder:
                continue
            seen_holder.add(hkey)
            alive = pf.get("alive")
            holder_rows.append((
                series_id, gid, rn, snap["team_id"], side,
                meta.get("map", ""), meta.get("patch", ""), series.get("event", ""),
                series.get("scheduled_start", ""),
                snap["player_id"], roster.get("player_name") or snap["name"],
                roster.get("character_name") or snap["character"],
                weapon, snap["money"], snap["loadout_value"], snap["net_worth"],
                sums.get("loadout"), sums.get("money"),
                wk.get(weapon) or 0, 1 if (pf.get("deaths") or 0) > 0 else 0,
                (1 if alive else 0) if alive is not None else None,
                facts["team_won"].get(snap["team_id"]), facts["duration"],
                1 if cost_ok else 0,
            ))

    team_rows_dict = {}
    for gid, segs in game_segments.items():
        meta = game_meta.get(gid)
        if not meta:
            continue
        for s in segs:
            rn = s.get("sequenceNumber")
            facts = seg_facts.get((gid, rn)) or {}
            for tm in s.get("teams") or []:
                tid = str(tm.get("id") or "")
                sums = team_sums.get((gid, rn, tid), {})
                team_rows_dict[(gid, rn, tid)] = (
                    series_id, gid, rn, tid, tm.get("side") or facts.get("team_side", {}).get(tid),
                    meta.get("map", ""), meta.get("patch", ""), series.get("event", ""),
                    series.get("scheduled_start", ""),
                    sums.get("loadout"), sums.get("money"),
                    facts.get("team_won", {}).get(tid),
                )
    team_rows = list(team_rows_dict.values())

    # --- position sample rows ------------------------------------------------
    pos_rows = []
    for smp in raw_samples.values():
        gid, pid, at = smp["game_id"], smp["player_id"], smp["occurred_at"]
        if gid not in valid_ids:
            continue
        rn, t_sec = locate(gid, at)
        if rn is None:
            continue
        roster = index["rosters"].get((gid, pid)) or {}
        info = player_info.get((gid, pid)) or {}
        pos_rows.append((
            series_id, gid, rn, t_sec, at,
            roster.get("team_id") or info.get("team_id"),
            pid, roster.get("player_name") or info.get("name"),
            roster.get("character_name") or info.get("character"),
            smp["x"], smp["y"], smp["source"], smp.get("vx"), smp.get("vy"), smp.get("vz"),
        ))

    # every segment weapon-kill > 0 (incl. non-freeze-end holders: mid-round
    # transfers of a dropped weapon show up here)
    kill_rows = []
    for (gid, rn), facts in seg_facts.items():
        for pid, pf in facts["players"].items():
            wk = pf.get("weapon_kills") or {}
            for weapon in WEAPONS:
                if wk.get(weapon):
                    kill_rows.append((series_id, gid, rn, pf.get("team_id"), pid, weapon, wk[weapon]))

    store.save_series(series_id, holder_rows, team_rows, pos_rows, maps,
                      datetime.now(timezone.utc).isoformat(), kill_rows)
    return {"series_id": series_id, "holder_rounds": len(holder_rows),
            "team_rounds": len(team_rows), "pos_samples": len(pos_rows)}


def ensure_ingested_op(store, index, data_dir, series_ids):
    extracted = []
    for sid in series_ids:
        if not store.is_ingested(sid):
            extracted.append(extract_operator_series(store, index, data_dir, sid))
    return extracted


# ---------------------------------------------------------------------------
# Aggregation for /api/operator
# ---------------------------------------------------------------------------
def _dicts(rows):
    return [dict(r) for r in rows]


def _pct(n, d):
    return round(100.0 * n / d, 1) if d else 0.0


def _eco_clause(band, col="team_loadout"):
    if band == "full":
        return f" AND {col} >= {ECO_FULL_MIN}"
    if band == "force":
        return f" AND {col} >= {ECO_FORCE_MIN} AND {col} < {ECO_FULL_MIN}"
    if band == "eco":
        return f" AND {col} < {ECO_FORCE_MIN}"
    return ""


def aggregate_operator(store, index, data_dir, payload):
    team_name = (payload.get("team") or "").strip()
    map_name = (payload.get("map") or "").strip().lower()
    if not team_name:
        raise ValueError("team is required")
    if not map_name or map_name == "all":
        raise ValueError("map is required — pick one map to profile")
    team_ids = engine.resolve_team_ids(index, team_name)
    if not team_ids:
        raise ValueError(f"unknown team: {team_name}")

    weapons, weapon = weapon_list(payload.get("weapon"))
    weapon_label = WEAPON_LABELS[weapon]
    cost = WEAPON_COSTS[weapon] if weapon in WEAPONS else dict(WEAPON_COSTS)
    side = normalize_side(payload.get("side"))
    agent_f = (payload.get("agent") or "").strip().lower()
    if agent_f in ("", "all", "all other agents"):
        agent_f = None
    player_f = (payload.get("player") or "primary").strip()
    if player_f.lower() in ("", "all"):
        player_f = "all"
    patch = normalize_patch_label(payload.get("patch"))
    eco_req = normalize_eco(payload.get("eco"))
    buckets_req = [b for b in (payload.get("buckets") or list(BUCKETS)) if b in BUCKETS] or list(BUCKETS)
    event_label = (payload.get("event") or "").strip() or "all"

    cand_series = set()
    for gid, g in index["valid_games"].items():
        if g["map"].lower() != map_name:
            continue
        if g["team1_id"] not in team_ids and g["team2_id"] not in team_ids:
            continue
        if not patch_window_matches(patch, g.get("patch", "")):
            continue
        srow = index["series_by_id"].get(g["series_id"], {})
        if not engine.event_matches(event_label, srow.get("event", "")):
            continue
        cand_series.add(g["series_id"])
    cand_series = sorted(cand_series)
    if not cand_series:
        raise ValueError("no valid series found for those filters — try another map/patch")
    extracted_now = ensure_ingested_op(store, index, data_dir, cand_series)

    placeholders = ",".join("?" * len(cand_series))
    team_ph = ",".join("?" * len(team_ids))
    base_params = list(cand_series) + sorted(team_ids)

    def holder_where(extra_player=False):
        w_ph = ",".join("?" * len(weapons))
        w = (f"series_id IN ({placeholders}) AND team_id IN ({team_ph})"
             f" AND lower(map) = ? AND weapon IN ({w_ph})")
        p = base_params + [map_name] + list(weapons)
        if side:
            w += " AND side = ?"
            p.append(side)
        if agent_f:
            w += " AND lower(agent) = ?"
            p.append(agent_f)
        return w, p

    hw, hp = holder_where()
    all_holders = _dicts(store.query(
        f"SELECT * FROM holder_rounds WHERE {hw}", hp))

    # denominator: team rounds (side-filtered; eco band when requested)
    tw = f"series_id IN ({placeholders}) AND team_id IN ({team_ph}) AND lower(map) = ?"
    tp = base_params + [map_name]
    if side:
        tw += " AND side = ?"
        tp.append(side)
    denom_rows = _dicts(store.query(f"SELECT * FROM team_rounds WHERE {tw}", tp))
    total_team_rounds = len({(r["game_id"], r["round_no"]) for r in denom_rows})
    denom_eco_rows = [r for r in denom_rows if eco_req is None or eco_band(r["team_loadout"]) == eco_req]
    total_rounds_denom = len({(r["game_id"], r["round_no"]) for r in denom_eco_rows})
    matches = len({r["series_id"] for r in denom_rows})

    # holders bar + primary (player scope ignored for concentration)
    by_player = {}
    for r in all_holders:
        e = by_player.setdefault(r["player_id"], {
            "player": r["player_name"], "playerId": r["player_id"],
            "rounds": 0, "weaponKills": 0, "agents": Counter(), "_rounds": set()})
        e["_rounds"].add((r["game_id"], r["round_no"]))
        e["agents"][r["agent"]] += 1
        e["weaponKills"] += r["weapon_kills"] or 0
    holders = []
    for e in by_player.values():
        e["rounds"] = len(e["_rounds"])
        holders.append(e)
    total_holder_rounds_all = sum(e["rounds"] for e in holders)
    holders.sort(key=lambda e: (-e["rounds"], -e["weaponKills"], e["player"] or ""))
    for e in holders:
        e["share"] = _pct(e["rounds"], total_holder_rounds_all)
        e["agents"] = [{"agent": a, "rounds": c} for a, c in e["agents"].most_common()]
        del e["_rounds"]
    primary = holders[0] if holders else None

    # scoped holder rows (player scope applied; eco filter applied later where noted)
    if player_f == "primary":
        scoped = [r for r in all_holders if primary and r["player_id"] == primary["playerId"]]
        scope_label = primary["player"] if primary else "primary holder"
    elif player_f == "all":
        scoped = list(all_holders)
        scope_label = "all holders"
    else:
        scoped = [r for r in all_holders if (r["player_name"] or "").lower() == player_f.lower()]
        scope_label = player_f
    scoped_player_ids = sorted({r["player_id"] for r in scoped})
    scoped_eco = [r for r in scoped if eco_req is None or eco_band(r["team_loadout"]) == eco_req]
    scoped_keys = {(r["game_id"], r["round_no"], r["player_id"]) for r in scoped_eco}

    # buy rate: any-holder rounds (agent-filtered, player-unscoped) / denominator rounds
    buy_holders = [r for r in all_holders if eco_req is None or eco_band(r["team_loadout"]) == eco_req]
    any_holder_round = {(r["game_id"], r["round_no"]) for r in buy_holders}
    buy_rate = _pct(len(any_holder_round), total_rounds_denom)

    # eco breakdown (player-scoped, eco-unfiltered context)
    eco_counts = Counter(eco_band(r["team_loadout"]) for r in scoped)
    eco_total = sum(eco_counts.values())
    eco_list = [{"band": b, "label": {"full": "Full-buy", "force": "Force-buy",
                                      "eco": "Eco / half-buy", "unknown": "Unknown"}[b],
                 "rounds": eco_counts.get(b, 0), "pct": _pct(eco_counts.get(b, 0), eco_total)}
                for b in ("full", "force", "eco", "unknown") if eco_counts.get(b, 0) or b != "unknown"]

    # after-loss (player-scoped, eco-unfiltered)
    next_holder_map = defaultdict(set)
    for r in all_holders:
        next_holder_map[(r["game_id"], r["round_no"], r["team_id"])].add(r["player_id"])
    team_round_keys = {(r["game_id"], r["round_no"], r["team_id"]) for r in denom_rows}
    loss_counts = Counter()
    for r in scoped:
        if not r["died"]:
            continue
        nxt = (r["game_id"], r["round_no"] + 1, r["team_id"])
        if nxt not in team_round_keys:
            continue
        holders_next = next_holder_map.get(nxt, set())
        if r["player_id"] in holders_next:
            loss_counts["same"] += 1
        elif holders_next:
            loss_counts["swap"] += 1
        else:
            loss_counts["none"] += 1
    loss_total = sum(loss_counts.values())
    after_loss = [
        {"key": "same", "label": f"Re-buys {weapon_label} (same player)", "count": loss_counts.get("same", 0),
         "pct": _pct(loss_counts.get("same", 0), loss_total)},
        {"key": "swap", "label": f"{weapon_label} on a different player", "count": loss_counts.get("swap", 0),
         "pct": _pct(loss_counts.get("swap", 0), loss_total)},
        {"key": "none", "label": f"No {weapon_label} next round", "count": loss_counts.get("none", 0),
         "pct": _pct(loss_counts.get("none", 0), loss_total)},
    ]

    # holder shift: ALL scoped rounds -> next round holder (same/swap/none)
    shift_counts = Counter()
    seen_scoped_rounds = set()
    for r in scoped:
        skey = (r["game_id"], r["round_no"], r["player_id"])
        if skey in seen_scoped_rounds:
            continue
        seen_scoped_rounds.add(skey)
        nxt = (r["game_id"], r["round_no"] + 1, r["team_id"])
        if nxt not in team_round_keys:
            continue
        holders_next = next_holder_map.get(nxt, set())
        if r["player_id"] in holders_next:
            shift_counts["same"] += 1
        elif holders_next:
            shift_counts["swap"] += 1
        else:
            shift_counts["none"] += 1
    shift_total = sum(shift_counts.values())
    holder_shifts = {
        "same": shift_counts.get("same", 0), "swap": shift_counts.get("swap", 0),
        "none": shift_counts.get("none", 0), "total": shift_total,
        "samePct": _pct(shift_counts.get("same", 0), shift_total),
        "swapPct": _pct(shift_counts.get("swap", 0), shift_total),
        "nonePct": _pct(shift_counts.get("none", 0), shift_total),
    }

    # mid-round transfer: segment kills credited to a player who was NOT the
    # freeze-end holder that round (dropped weapon picked up mid-round)
    w_ph = ",".join("?" * len(weapons))
    kill_rows_q = _dicts(store.query(
        f"SELECT * FROM weapon_kill_rounds WHERE series_id IN ({placeholders})"
        f" AND team_id IN ({team_ph}) AND weapon IN ({w_ph})",
        base_params + list(weapons)))
    freeze_holder_map = defaultdict(set)
    for r in all_holders:
        freeze_holder_map[(r["game_id"], r["round_no"], r["team_id"], r["weapon"])].add(r["player_id"])
    transfer_rounds_set, transfer_kills = set(), 0
    side_by_key = {(d["game_id"], d["round_no"], d["team_id"]): d["side"] for d in denom_rows}
    for kr in kill_rows_q:
        g = index["valid_games"].get(kr["game_id"])
        if not g or g["map"].lower() != map_name:
            continue
        if side and side_by_key.get((kr["game_id"], kr["round_no"], kr["team_id"])) != side:
            continue
        holders_here = freeze_holder_map.get((kr["game_id"], kr["round_no"], kr["team_id"], kr["weapon"]), set())
        if holders_here and kr["player_id"] not in holders_here:
            transfer_rounds_set.add((kr["game_id"], kr["round_no"], kr["team_id"]))
            transfer_kills += kr["kills"] or 0
    transfer_rounds = len(transfer_rounds_set)

    # position samples for scoped players + all teammates (aggression)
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

    def fetch_samples(player_ids):
        if not player_ids:
            return []
        p_ph = ",".join("?" * len(player_ids))
        rows = _dicts(store.query(
            f"SELECT * FROM pos_samples WHERE series_id IN ({placeholders})"
            f" AND team_id IN ({team_ph}) AND player_id IN ({p_ph})",
            base_params + list(player_ids)))
        out = []
        for r in rows:
            g = index["valid_games"].get(r["game_id"])
            if g and g["map"].lower() == map_name:
                out.append(r)
        return out

    scoped_samples = fetch_samples(scoped_player_ids)
    samples_by_key = defaultdict(list)
    for s in scoped_samples:
        samples_by_key[(s["game_id"], s["round_no"], s["player_id"])].append(s)

    # spawn labels (ATK/DEF) for direction fallbacks + aggression projection
    spawns = {}
    for l in geometry.get_map_labels(map_name) or []:
        if l.get("label") in ("ATK", "DEF"):
            spawns[l["label"]] = (l["u"], l["v"])

    def enemy_spawn_for(side_val):
        return spawns.get("ATK") if side_val == "defender" else spawns.get("DEF")

    def rep_direction(rep, u, v, side_val):
        """(du, dv, source): supplement aim if sampled, else toward enemy spawn."""
        vx, vy = rep.get("vx"), rep.get("vy")
        if vx is not None and vy is not None:
            du, dv = geometry.view_to_minimap_dir(map_name, vx, vy)
            if du or dv:
                return du, dv, "aim"
        es = enemy_spawn_for(side_val)
        if es:
            d = direction_toward(u, v, es[0], es[1])
            if d:
                return d[0], d[1], "spawn_axis"
        return 0.0, -1.0, "spawn_axis"

    key_side = {(r["game_id"], r["round_no"], r["player_id"]): r["side"] for r in scoped_eco}

    buckets_out = {}
    top_cluster_early = None
    for bname in buckets_req:
        reps = {}
        for key in scoped_keys:
            rep = representative(samples_by_key.get(key, []), bname)
            if rep is not None:
                reps[key] = rep
        by_round = defaultdict(list)
        for (gid, rn, pid), rep in reps.items():
            by_round[(gid, rn)].append(rep)
        clusters = []
        grid = [[0] * GRID_COLS for _ in range(GRID_ROWS)]
        points = []
        rep_items = sorted(reps.items(), key=lambda kv: (kv[1]["occurred_at"] or "", kv[0]))
        for (gid, rn, pid), rep in rep_items:
            u, v = geometry.world_to_minimap(map_name, rep["x"], rep["y"], fallback_bounds=fallback_bounds)
            gx = min(GRID_COLS - 1, max(0, int(u * GRID_COLS)))
            gy = min(GRID_ROWS - 1, max(0, int(v * GRID_ROWS)))
            grid[gy][gx] += 1
            pdu, pdv, psrc = rep_direction(rep, u, v, key_side.get((gid, rn, pid)))
            points.append({
                "u": round(u, 4), "v": round(v, 4), "x": rep["x"], "y": rep["y"],
                "player": rep["player_name"], "agent": rep["agent"],
                "gameId": gid, "round": rn, "seriesId": rep["series_id"],
                "at": rep["occurred_at"], "t": rep["t_sec"], "source": rep["source"],
                "du": round(pdu, 4), "dv": round(pdv, 4), "dirSource": psrc,
            })
        if reps:
            keys_list = list(reps.keys())
            pts = [(reps[k]["x"], reps[k]["y"]) for k in keys_list]
            labels = engine.dbscan(pts, eps=engine.DBSCAN_EPS_CM, min_samples=engine.DBSCAN_MIN_SAMPLES)
            cl = defaultdict(list)
            for i, lab in enumerate(labels):
                if lab >= 0:
                    cl[lab].append(keys_list[i])
            raw_clusters = []
            for _lab, ks in cl.items():
                cx_cm = sum(reps[k]["x"] for k in ks) / len(ks)
                cy_cm = sum(reps[k]["y"] for k in ks) / len(ks)
                u, v = geometry.world_to_minimap(map_name, cx_cm, cy_cm, fallback_bounds=fallback_bounds)
                zone = geometry.nearest_callout(map_name, u, v) or ""
                examples, seen = [], set()
                for k in sorted(ks, key=lambda kk: reps[kk]["occurred_at"] or ""):
                    ek = (reps[k]["series_id"], reps[k]["game_id"], reps[k]["round_no"])
                    if ek in seen:
                        continue
                    seen.add(ek)
                    examples.append({"seriesId": ek[0], "gameId": ek[1], "round": ek[2],
                                     "at": reps[k]["occurred_at"], "player": reps[k]["player_name"]})
                    if len(examples) >= 5:
                        break
                aim_dirs = []
                for k in ks:
                    r0 = reps[k]
                    if r0.get("vx") is not None and r0.get("vy") is not None:
                        ad = geometry.view_to_minimap_dir(map_name, r0["vx"], r0["vy"])
                        if ad[0] or ad[1]:
                            aim_dirs.append(ad)
                cdir = circular_mean_dir(aim_dirs)
                if cdir:
                    cdu, cdv, csrc = cdir[0], cdir[1], "aim"
                else:
                    maj_side = Counter(key_side.get(k) for k in ks).most_common(1)[0][0]
                    cdu, cdv, csrc = rep_direction({"vx": None, "vy": None}, u, v, maj_side)
                raw_clusters.append({
                    "cx": round(u, 4), "cy": round(v, 4), "zoneName": zone,
                    "pct": _pct(len(ks), len(reps)), "roundsHit": len(ks),
                    "roundsSampled": len(reps), "points": len(ks), "examples": examples,
                    "du": round(cdu, 4), "dv": round(cdv, 4), "dirSource": csrc,
                })
            raw_clusters.sort(key=lambda c: (-c["pct"], -c["roundsHit"], c["zoneName"] or "", c["cx"], c["cy"]))
            for rank, c in enumerate(raw_clusters, 1):
                c["id"] = rank
                c["rank"] = rank
                clusters.append(c)
        buckets_out[bname] = {
            "grid": {"cols": GRID_COLS, "rows": GRID_ROWS, "values": grid},
            "clusters": clusters[:8],
            "points": points,
            "sampledRounds": len(reps),
            "totalHolderRounds": len(scoped_keys),
        }
        if bname == "0-20" and clusters and top_cluster_early is None:
            top_cluster_early = clusters[0]
    # aggression proxy on 0-20 reps vs same-round teammates
    forward = {"forwardPct": 0.0, "sampledRounds": 0}
    if scoped_keys:
        # spawn labels are keyed by label text (ATK/DEF), kind is 'spawn'
        spawns = {}
        for l in geometry.get_map_labels(map_name) or []:
            if l.get("label") in ("ATK", "DEF"):
                spawns[l["label"]] = (l["u"], l["v"])
        if "ATK" in spawns and "DEF" in spawns:
            # fetch all team players' samples in candidate series (bounded by map+team)
            extra = _dicts(store.query(
                f"SELECT * FROM pos_samples WHERE series_id IN ({placeholders}) AND team_id IN ({team_ph})",
                base_params))
            extra = [r for r in extra
                     if (index["valid_games"].get(r["game_id"]) or {}).get("map", "").lower() == map_name]
            by_key_all = defaultdict(list)
            for s in extra:
                by_key_all[(s["game_id"], s["round_no"], s["player_id"])].append(s)

            def rep_uv(key, table):
                rep = representative(table.get(key, []), "0-20")
                if rep is None:
                    return None
                return geometry.world_to_minimap(map_name, rep["x"], rep["y"], fallback_bounds=fallback_bounds)

            holder_side = {(r["game_id"], r["round_no"], r["player_id"]): r["side"] for r in scoped_eco}
            fwd_n = sampled_n = 0
            # teammate pids per (game,round,team) from pos samples reps
            for key in scoped_keys:
                gid, rn, pid = key
                huv = rep_uv(key, samples_by_key)
                if huv is None:
                    continue
                hside = holder_side.get(key) or "defender"
                own = spawns["DEF"] if hside == "defender" else spawns["ATK"]
                enemy = spawns["ATK"] if hside == "defender" else spawns["DEF"]
                hp = spawn_projection(huv[0], huv[1], own, enemy)
                mate_projs = []
                for (g2, r2, p2), lst in by_key_all.items():
                    if g2 == gid and r2 == rn and p2 != pid:
                        muv = representative(lst, "0-20")
                        if muv is not None:
                            mu, mv = geometry.world_to_minimap(map_name, muv["x"], muv["y"], fallback_bounds=fallback_bounds)
                            mate_projs.append(spawn_projection(mu, mv, own, enemy))
                if not mate_projs:
                    continue
                mate_projs.sort()
                med = mate_projs[len(mate_projs) // 2] if len(mate_projs) % 2 else 0.5 * (mate_projs[len(mate_projs) // 2 - 1] + mate_projs[len(mate_projs) // 2])
                sampled_n += 1
                if hp > med:
                    fwd_n += 1
            forward = {"forwardPct": _pct(fwd_n, sampled_n), "sampledRounds": sampled_n}

    # insight + anti-strat
    side_label = side if side else "both halves"
    primary_agent = ""
    if primary and primary.get("agents"):
        primary_agent = primary["agents"][0]["agent"]
    # scoped subject (primary holder, a specifically picked player, or the
    # top holder when player=all) — insight/clusters must describe THIS player
    subj_name, subj_agent, subj_rounds = scope_label, "", 0
    subj_share = 0.0
    if scoped:
        subj_counter = Counter(r["player_name"] for r in scoped)
        subj_name = subj_counter.most_common(1)[0][0]
        subj_agent = Counter(r["agent"] for r in scoped if r["player_name"] == subj_name).most_common(1)[0][0] if any(r["player_name"] == subj_name for r in scoped) else ""
        subj_rounds = len({(r["game_id"], r["round_no"]) for r in scoped if r["player_name"] == subj_name})
        subj_share = _pct(subj_rounds, total_holder_rounds_all)
    possessive = team_name + ("'" if team_name.endswith("s") else "'s")
    top_early = top_cluster_early
    if top_early is None:
        for bname in buckets_req:
            if buckets_out[bname]["clusters"]:
                top_early = buckets_out[bname]["clusters"][0]
                break
    if primary and scoped_keys:
        if top_early and top_early.get("zoneName"):
            zone_bit = f" in {top_early['zoneName']} ({top_early['cx']:.2f}, {top_early['cy']:.2f})"
        elif top_early:
            zone_bit = f" at ({top_early['cx']:.2f}, {top_early['cy']:.2f})"
        else:
            zone_bit = ""
        sampled_bit = ""
        b0 = buckets_out.get("0-20")
        if b0 and b0["sampledRounds"]:
            sampled_bit = (f" in {b0['clusters'][0]['pct']}% of sampled 0–20s holder rounds"
                           f" ({b0['clusters'][0]['roundsHit']}/{b0['sampledRounds']})") if b0["clusters"] else ""
        insight = (
            f"{possessive} {weapon_label} ({subj_name} · {subj_agent})"
            f"{zone_bit} — {weapon_label} in {buy_rate}% of {side_label} rounds"
            f" ({len(any_holder_round)}/{total_rounds_denom} rounds, {matches} matches),"
            f" holding {subj_share}% of holder rounds{sampled_bit}."
            + (f" Forward-setup proxy {forward['forwardPct']}%." if forward["sampledRounds"] else "")
        )
        anti = (
            f"Suggested response (coach-editable): default info away from {scope_label}'s opening "
            f"{weapon_label} angle{zone_bit} before committing; trade-clear with numbers rather than "
            f"dry-peeking. After the holder dies, expect {after_loss[0]['pct']}% same-player re-buy / "
            f"{after_loss[1]['pct']}% holder swap next round — call the rotation, don't re-peek blind."
        ) if top_early else (
            f"Suggested response (coach-editable): no dominant early {weapon_label} zone in this sample — "
            f"expect reactive setups; play for info before executing and punish the {primary['share']}% "
            f"concentration on {primary['player']} when the {weapon_label} shows."
        )
    elif all_holders:
        insight = (f"{team_name} held the {weapon_label} in {len(any_holder_round)}/{total_rounds_denom} "
                   f"{side_label} rounds ({buy_rate}%, {matches} matches) but the scoped holder sample is empty.")
        anti = "No scoped holder pattern to punish — widen the filters (player/agent/eco) before prep."
    else:
        insight = (f"No {weapon_label} rounds found for {team_name} on {map_name.capitalize()} "
                   f"({side_label}) across {total_rounds_denom} team rounds.")
        anti = f"Expect no {weapon_label} threat on this map/side — prep utility and rifles instead."

    # per-weapon counts for the result-section Operator/Odin toggles —
    # always over BOTH weapons so each chip shows its true round count
    # regardless of the currently selected weapon.
    pw_w = f"series_id IN ({placeholders}) AND team_id IN ({team_ph}) AND lower(map) = ? AND weapon IN (?,?)"
    pw_p = base_params + [map_name, "operator", "odin"]
    if side:
        pw_w += " AND side = ?"
        pw_p.append(side)
    if agent_f:
        pw_w += " AND lower(agent) = ?"
        pw_p.append(agent_f)
    all_weapon_holders = _dicts(store.query(f"SELECT * FROM holder_rounds WHERE {pw_w}", pw_p))
    per_weapon = {}
    for w in WEAPONS:
        w_rounds = {(r["game_id"], r["round_no"]) for r in all_weapon_holders
                    if r["weapon"] == w and (eco_req is None or eco_band(r["team_loadout"]) == eco_req)}
        per_weapon[w] = {"rounds": len(w_rounds), "buyRate": _pct(len(w_rounds), total_rounds_denom)}

    cost_ok_rounds = sum(1 for r in scoped_eco if r.get("cost_ok"))
    lethality = (round(sum(r["weapon_kills"] or 0 for r in scoped_eco) / len(scoped_eco), 2)
                 if scoped_eco else 0.0)

    return {
        "ok": True,
        "demo": False,
        "insight": insight,
        "antiStrat": anti,
        "evidence": {
            "matches": matches,
            "rounds": total_rounds_denom,
            "opRounds": len(any_holder_round),
            "holderRounds": len(scoped_keys),
            "buyRate": buy_rate,
            "weapon": weapon,
            "weaponCost": cost,
            "costOkRounds": cost_ok_rounds,
            "primaryHolder": ({"name": primary["player"], "agent": primary_agent,
                               "share": primary["share"], "rounds": primary["rounds"]}
                              if primary else None),
            "scopedPlayer": scope_label,
            "scopedHolder": ({"name": subj_name, "agent": subj_agent,
                              "rounds": subj_rounds, "share": subj_share} if scoped else None),
            "lethalityPerRound": lethality,
            "transferRounds": transfer_rounds,
            "transferKills": transfer_kills,
            "perWeapon": per_weapon,
            "map": map_name,
            "side": side_label,
            "teamIds": sorted(team_ids),
            "candidateSeries": len(cand_series),
            "extractedNow": len(extracted_now),
        },
        "bounds": {"minX": min_x, "minY": min_y, "maxX": max_x, "maxY": max_y},
        "calibrated": bool(calib),
        "mapLabels": geometry.get_map_labels(map_name),
        "buckets": buckets_out,
        "holders": holders,
        "eco": eco_list,
        "afterLoss": after_loss,
        "holderShifts": holder_shifts,
        "aggression": forward,
        "methodology": {
            "possession": ("Freeze-end inventory snapshot (post-buy). Credits corroborate: "
                           "Operator 4,700 / Odin 3,200 must be covered by the holder's loadoutValue."),
            "forward": ("Forward proxy (0–20s): the holder's representative position is projected onto the "
                        "own-spawn→enemy-spawn axis in minimap UV; a round counts as forward when that "
                        "projection beats the median of the same-round teammates' projections. "
                        "Sampled rounds only — the denominator is shown."),
            "holderShift": ("Holder shift: every scoped holder round with a next round in the same game, "
                            "classified by next round's freeze-end holder — same player / different player / "
                            "no weapon. The after-loss table restricts this to rounds where the holder died."),
            "transfer": ("Mid-round transfer: rounds where segment weaponKills credits a player who was not "
                         "the freeze-end holder (dropped weapon picked up and used in the same round)."),
            "heatmap": ("Smooth density heat (orange→red→yellow) over the calibrated minimap. "
                        "Numbered pins are DBSCAN setup clusters ranked by % of sampled holder rounds "
                        "in that bucket; the % label sits beside each pin number."),
        },
    }
