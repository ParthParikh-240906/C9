# Backend Plan — Operator Tendency & Sniper Profiler

Status: agreed scope (2026-12-20). Decisions locked with team:
1. **Bucket representative = first position sample in bucket**, `t0 = freeze-end`, `t<0` excluded.
2. **Real calibrated minimaps** (reuse Utility `geometry.py` + `maps.json` + minimap PNGs), not schematic canvas.
3. **MVP = Operator only** (extractor + cache + `/api/operator` + real frontend wiring). Player-compare and Scout reuse are stretch.
4. **Default event scope = all events** (no tournament filter unless added later), lazy per-series ingestion like Utility.

This plan supersedes §3–§5 of `plan.md` where they conflict. `plan.md` was written before inspecting feeds; the corrections below are verified against real data (spike: series `2748743`, EG vs LOUD, Split+Pearl).

---

## 1. What the hackathon asks (Devpost Category 1)

Visual, coach-ready tool (not a chatbot) that surfaces a data-backed insight like:

> *"Team C's primary Operator player holds aggressive angles at Location D, 80% between 0–20s in the round, and only 10% between 20–40s."*

Required ingredients: buy/possession frequency, who holds it (player/agent, shifts), where they set up by round-time, economy context; dynamic filters (team/map/player/agent/patch/side/weapon); **evidence on every number** (rounds/matches analyzed); JetBrains tooling story; working demo + repo + 3-min video. Combining both blueprints is allowed; anti-strat suggestions + Cloud9 self-scout are the “next level” differentiators.

## 2. Repo state today

| Piece | State |
|---|---|
| Utility engine (`backend/engine.py`, `store.py`, `geometry.py`, `/api/utility`) | **Done.** Streaming single-pass extractors, SQLite cache (`work/utility_cache.sqlite3`), DBSCAN setups, calibrated 1:1 minimaps, wired UI (`renderReal`). Reuse all of it. |
| Operator page (`frontend/operator/`) | UI shell done, **100% seeded demo** (`renderDemo` in `operator.js`). Calls `POST /api/operator` → 404 → demo fallback. Payload already defined: `{dataPath, team, map, side, weapon, player, agent, patch, eco, buckets[]}`. |
| Scout page | Demo-only. Out of MVP scope; will reuse this engine later. |
| Data (`Data/`, gitignored) | 857 VAL series, 856 supplements, `meta/` (2,081 games, 20,878 roster rows). Never commit data or derived DBs. |

## 3. Verified data realities (spike findings — trust these over `plan.md`)

1. **No purchase events.** `player-pickedUp-item` is Spike-only (113/113 in spike series). Possession is snapshot-derived. ✅ plan was right.
2. **⚠️ Freeze-*start* inventory is stale carry-over** from the previous round end (post-buy purchases happen *during* freeze). **Freeze-*end* (`round-ended-freezetime` full state) is the true post-buy snapshot.** Plan §3 saying “round-start/freeze snapshots” would silently carry last round’s weapon into eco rounds. Fix: possession = inventory at freeze-end.
3. **Cross-validation works:** freeze-end Operator holders vs per-round segment `weaponKills.operator` → 14/14 player-rounds matched, 0 misses (spike). Segment `weaponKills` is per-round; game-level `weaponKills` is cumulative — don't diff blindly.
4. **Partial-state `inventory` is delta-only** (Spike pickup/drop fragments like `[]`, `[spike]`). Never use partial inventory for possession. Partial `actor/target.state.game.position` **is** a full position sample (5,315/series in spike).
5. **Position samples are event-driven, not continuous.** Sources: freeze-end full state (t=0, opening setup — every round), plant/round-end full states, partial kill/damage/ability positions, supplement cast positions. Spike coverage per holder-round: **0–20s 29/29, 20–40s 13/29 (~45%), 40s+ 29/29.** The 20–40s bucket *must* show its sampled denominator or percentages lie.
6. **Segment `startedAt` = freeze-start**, not action start. Round assignment for any timestamp: bisect segment starts; `t = occurred_at − freeze_end[round]`. Freeze-end ordinal ↔ segment order is a fallback only; prefer timestamp bisect (robust to rollbacks/two-session files).
7. **Full states contain stale finished games.** Only sample positions/possession from the *current* game (`seriesState.games[-1]`, or partial `state.game.id`).
8. **Agents change per game** (spike: icy = Raze on Split, Jett on Pearl). Always join per-game rosters / snapshot character; never cache agent per series.
9. **Odin is rare** (0 inventory lines in 4/5 sampled series, present in 1). Same pipeline with `weapon=odin` is nearly free; UI must handle empty results gracefully.
10. **Hygiene:** `session_valid` only (via existing `load_index`), rolled-back games excluded automatically (not in `meta/games.csv`), skip empty series `2855902` (no games), two-session files (`2855006`, `2890336`) work via per-`game_id` keying. Multi-holder rounds exist (carry + new buy) — buy-rate counts rounds once, holder shares count holder-rounds.

Spike headline the tool must reproduce: EG on Split defence — yay (Chamber) holds Operator in 8 defence holder-rounds, freeze-end positions forward (e.g. Split B-side aggression), segment Operator kills confirm.

## 4. Architecture (mirror Utility exactly)

```
backend/operator_engine.py   NEW  extraction + aggregation (imports engine.load_index/resolve_team_ids/patch_matches/dbscan, geometry.*)
backend/operator_store.py    NEW  SQLite cache → work/operator_cache.sqlite3 (gitignored), own schema version
backend/main.py              EDIT add POST /api/operator (copy /api/utility pattern)
backend/test_operator.py     NEW  unit tests (no Data/ needed) + golden checks documented
frontend/operator/operator.js EDIT renderReal() replaces seeded demo when backend responds
frontend/operator/index.html EDIT minimap <img> behind each bucket canvas; patch dropdown values fixed
frontend/css/styles.css      EDIT .op-map positioning (absolute img+canvas, aspect-ratio 1/1)
```

No new dependencies. Python 3.14 `compression.zstd` with `zstandard` fallback (already in `requirements.txt`).

### 4.1 Cache schema (`work/operator_cache.sqlite3`)

```sql
holder_rounds(           -- one row per (series,game,round,team,player,weapon) held at freeze-end
  series_id, game_id, round_no, team_id, side, map, patch, event, scheduled_start,
  player_id, player_name, agent, weapon,                 -- weapon ∈ {operator, odin}
  money, loadout_value, net_worth, team_loadout, team_money,
  weapon_kills, died, alive_end, round_won, round_duration_sec,
  PRIMARY KEY(series_id, game_id, round_no, team_id, player_id, weapon))

team_rounds(             -- denominator: one row per team per round
  series_id, game_id, round_no, team_id, side, map, patch, event, scheduled_start,
  team_loadout, team_money, won,
  PRIMARY KEY(game_id, round_no, team_id))

pos_samples(             -- every position sample for every player (aggression baseline needs teammates)
  series_id, game_id, round_no, t_sec, occurred_at,
  team_id, player_id, player_name, agent, x, y, source,  -- source: full_freeze_end|full|partial_actor|partial_target|supplement:<ability>
  PRIMARY KEY(game_id, player_id, occurred_at, x, y))    -- dedup repeated full-state snapshots

maps(map PK, min_x, min_y, max_x, max_y)                 -- map.bounds fallback (same as Utility)
ingested_op(series_id PK, extracted_at, holder_round_count)
```
Indexes: `(team_id,map,weapon)` on holder_rounds, `(game_id,round_no,player_id)` on pos_samples, `(team_id,map,side)` on team_rounds.

### 4.2 Extractor — `extract_operator_series(store, index, data_dir, series_id)`

One GRID pass + one supplement pass per series, substring pre-filter before JSON decode (markers: `includesFullState":true`, `round-ended-freezetime`, `player-used-ability`, `player-killed-player`, `player-damaged-player`, `player-selfdamaged-player`, `player-completed-plantBomb`, `player-pickedUp-item`, `player-dropped-item`). Valid games only (`index["games_by_series"]`).

GRID pass, tracking `current_game` (full-state `games[-1].id`, else partial `state.game.id`):
1. `freeze_ends[game]`: ordered `occurredAt` of `round-ended-freezetime`.
2. `full_games[game] = latest full game dict` (segments + map bounds at end).
3. **Freeze-end snapshots:** on `round-ended-freezetime`, from that event's current-game teams/players record per player: inventory item ids → `has_operator/has_odin`, `money/loadoutValue/netWorth`, position sample `source=full_freeze_end`, team loadout/money sums. Key by timestamp; round_no resolved later by bisect (segment containing freeze-end).
4. **All full states:** position sample per player of current game only, `source=full`.
5. **Partials:** `actor`+`target` `state.game.position` → samples `partial_actor/target` (player id from object `id`).

Post-pass: segments per game sorted by `sequenceNumber` → `locate(game, at) -> (round_no, t_sec)` = Utility's bisect pattern (segment starts + `freeze_ends[idx]` base). Build `holder_rounds` by joining freeze-end snapshots to segment facts: `weapon_kills = seg_player.weaponKills[weapon]`, `died = seg deaths>0`, `alive_end = seg alive`, `round_won = seg team won`, duration parsed from ISO-8601 `duration`. Build `team_rounds` from snapshots (loadout/money) + segment sides/won. Assign `round_no/t_sec` to all samples; drop samples in games with no segments.

Supplement pass: **all** abilities (not the placeable taxonomy — any cast is a position sample), `quality=="ok"` + `in_grid`, `interpolated.position`, `source=supplement:<ability>`, same `locate()`.

Save transactionally (delete series rows in all tables, insert, mark ingested) — same pattern as `Store.save_series`.

### 4.3 Aggregation — `aggregate_operator(store, index, data_dir, payload)`

Normalize payload (tolerant of current frontend strings):
- `side`: Defence→`defender`, Attack→`attacker`, Both halves/absent→None.
- `weapon`: `operator|odin` (default operator). `agent`: slug or all. `eco`: text → band (below).
- `player`: `primary` (default) / specific name / `all`. Primary computed from holder-rounds *before* player scoping (max holder-rounds, tie-break kills); heatmaps/eco/after-loss then scoped to primary. Holder bars always show everyone.
- `patch`: fix frontend to Utility-style values (`""`, `13.x`, exact `13.05`…) — `engine.patch_matches` already handles both. Backend also regex-extracts `(\d+\.x|\d+\.\d+)` from legacy strings as belt-and-braces.
- Candidates: `valid_games` filtered by team+map+patch (all events default), `ensure_ingested_op` lazily.

Metrics (every % ships its denominator):
| Metric | Definition |
|---|---|
| Buy rate | distinct rounds with ≥1 holder ÷ team rounds (same side/patch/eco-band filters) |
| Holder share | holder-rounds by player ÷ total holder-rounds; agents listed per player |
| Bucket heatmaps | per holder-round, representative = **earliest sample with t in bucket** (source priority breaks t-ties: freeze_end > supplement > full > partial). DBSCAN eps=400cm/min=3 (reuse `engine.dbscan`) over reps → clusters with centroid→UV (`geometry.world_to_minimap`), `zoneName=geometry.nearest_callout`, `pct = cluster rounds ÷ sampled rounds in bucket`. 48×48 UV heat grid from reps. |
| Aggression proxy (labelled as proxy) | spawn-axis projection in UV: own-spawn label (DEF/ATK from `maps.json`) → enemy spawn. Holder “forward” if rep projection > median of same-round teammates' 0–20 reps. % over rounds with both samples. |
| Eco bands (team loadout at freeze-end) | full ≥18000 · force 10000–17999 · eco <10000 (definitions shown in UI). Eco filter applies to holder sample *and* denominator consistently. |
| After-loss | holder died (segment deaths) → next round same game/team: same player re-holds / different player / nobody. % of loss rounds with a next round. |
| Lethality | Σ segment `weaponKills[weapon]` ÷ holder-rounds (scoped). |

Response (mirrors `/api/utility` + what `operator.js` demo renders):
```json
{ "ok": true, "demo": false,
  "insight": "…Devpost-shaped sentence…", "antiStrat": "…seeded template…",
  "evidence": { "matches":0, "rounds":0, "opRounds":0, "holderRounds":0, "buyRate":0,
                "primaryHolder":{"name":"…","agent":"…","share":0}, "candidateSeries":0, "extractedNow":0 },
  "bounds": {...}, "calibrated": true, "mapLabels": [...],
  "buckets": { "0-20": { "grid":{"cols":48,"rows":48,"values":[[…]]},
                         "clusters":[{"id":0,"cx":0.0,"cy":0.0,"pct":0,"roundsHit":0,"roundsSampled":0,"zoneName":"…","examples":[…]}],
                         "points":[{"u":0,"v":0,"player":"…","agent":"…","round":0,"seriesId":"…","at":"…","t":0,"source":"…"}],
                         "sampledRounds":0, "totalHolderRounds":0 }, "20-40": {…}, "40+": {…} },
  "holders": [{"player":"…","playerId":"…","agents":[{"agent":"…","rounds":0}],"rounds":0,"share":0,"weaponKills":0}],
  "eco": [{"band":"full","pct":0,"rounds":0}, …],
  "afterLoss": [{"label":"same","pct":0,"count":0}, …],
  "aggression": {"forwardPct":0, "sampledRounds":0} }
```
Empty holder sample → `ok:true` with zeroed buckets + honest insight (“no Operator rounds in sample”), never an error the UI turns into fake demo data. `ValueError` only for unknown team / no candidate series (Utility pattern).

Headline generator (Devpost sentence, real numbers):
> *"{Team}'s primary Operator ({player} · {agent}) camps {zone} in {pct}% of sampled 0–20s {side} holder rounds ({n}/{N}, {matches} matches) and plays forward in {fwd}% — bought in {buyRate}% of {side} rounds."*

### 4.4 Frontend wiring

- `operator.js`: add `renderReal(resp)` next to existing `renderDemo`; on `resp.ok` render real fields (insight, chips incl. buy rate + primary share, holder bars, eco bars, after-loss table, anti-strat) and per bucket `C9.drawHeatGrid(canvas, grid.values, clusters, sel, {transparent:true, fitStage:true, smooth:true})` with cluster pins (`cx,cy,pct,rank`). Hide demo badge. Keep demo fallback only when backend unreachable. Switch fake `runProgress` → `C9.beginProgress` (Utility pattern).
- `operator/index.html`: each bucket figure becomes `<div class="mapbox op-map"><img class="op-map-bg"><canvas id="heat0">…`; JS sets `img.src="../assets/maps/"+map+".png"` and redraws on load. Caption gains sampled denominator: `"0–20s · Opening setup — 29/29 holder rounds sampled"`.
- Patch dropdown: replace prose options with `value=""` All, `13.x/12.x/11.x/10.x` windows (backend-native). Player/agent hardcoded dropdowns stay(cosmetic debt; primary-holder path is the demo path).

## 5. Build phases

| Phase | Work | Acceptance |
|---|---|---|
| P0 | Pure helpers (`possession_from_inventory`, `eco_band`, `bucket_of`, representative pick, projection) + `operator_store.py` schema | Unit tests green, no Data needed |
| P1 | Extractor (§4.2), run on `2748743` + 1 GC series (check Odin on `2934511`) | **Golden:** 29 holder-rounds total; EG Split defence primary yay/Chamber = 8; bucket coverage 29/29, 13/29, 29/29; segment-kill cross-check ≥ spike (14/14) |
| P2 | Aggregation + `POST /api/operator` | curl yields Devpost-shaped insight + full JSON shape above for `Cloud9/Haven/Defence/operator` and an Odin-empty case |
| P3 | Frontend `renderReal` + minimap buckets + patch fix | Real maps/heat/pins match Utility quality; demo badge hidden; backend-off still shows labelled demo |
| P4 | Tests, cold-start runbook check (`STL_DATA_DIR`, fresh venv), hand-verify 3 headline numbers from raw feed, README/methodology notes | Judge-clone test passes; `git ls-files` shows no data/cache |

Stretch (post-MVP): player-compare view, holder-dropdown population from response, `/api/scout` operator summary reuse, secondary (mid-round pickup) possession pass, recency weighting.

## 6. Risks / honesty rules

- ❌ Freeze-start possession (stale) — freeze-end only (§3.2). Methodolgy copy must say “snapshot-derived at freeze-end; mid-round pickups of dropped weapons are not primary possession (cross-checked vs segment kills)”.
- ❌ Continuous-tracking claims — sampled positions; every bucket shows sampled/total holder rounds.
- ❌ Calling aggression exact — “forward proxy vs same-round teammates” in UI copy.
- ❌ Partial inventory, name-joins, stale other-game full-state samples, agent caching per series.
- ❌ Committing `work/operator_cache.sqlite3` or any extract (gitignored; pre-push grep as in Utility plan).
- Cold first run streams ~10–40 candidate series server-side; 180s `callBackend` timeout already accommodates this; progress bar covers perception.

## 7. Demo script (3 min, unchanged beats)

1. “Who buys the Operator, and where do they camp?” → pick opponent + map + Defence.
2. Insight sentence + evidence chips (buy rate, primary share) — “one-player weapon”.
3. Flip 0–20s → 20–40s → 40s+ minimaps; aggression proxy; sampled denominators visible.
4. Eco bars + after-loss table.
5. Anti-strat card; self-scout toggle = same query with team Cloud9.
