# Plan — Operator Tendency and Sniper Profiler

**Hackathon fit:** Cloud9 x JetBrains *Sky's The Limit 2026*, **Category 1 (VAL/GC)** — featured blueprint #2.
**One-line pitch:** For every opponent, answer visually: *who buys the Operator, on which rounds, and where do they set up in the first 20 seconds?*

Devpost's example insight to aim at: *"Team C's primary Operator player holds aggressive angles at Location D, 80% between 0–20s in the round, and only 10% between 20–40s."* Build the tool so that exact sentence (with real numbers) falls out of the UI.

---

## 1. What you are building

A coach-facing profiler (visual, not a chatbot) that for any opponent team/map shows:

1. **Possession:** % of rounds with an Operator (toggle: Odin), by player and by agent — does it stay on one player (e.g. Jett/Chamber) or shift?
2. **Setup heatmaps:** where the Operator holder plays, split by round-time bucket (0–20s / 20–40s / 40s+) and side — aggressive forward angles vs passive pixel-angles made visible.
3. **Economy context:** Operator bought on full-buy / force / eco rounds; what happens after they lose it (next-round holder).
4. **Evidence chips** on everything: rounds analyzed, matches, Operator rounds — coaches must see how strong a pattern is.

Out of scope for MVP: peeking/scoping simulation, hit-validation. This is tendency profiling from telemetry, not aim analysis.

## 2. Data you have (verified against your local `Data/` clone)

Your local data lives in `../Data/` relative to this folder (`../../Data` from inside this folder). It is **gitignored — never commit it**. Point code at it via env var:

```python
DATA_DIR = pathlib.Path(os.environ.get("STL_DATA_DIR", "../Data"))
```

| Source | What it gives you | Key fields |
|---|---|---|
| `Data/val/events_{seriesId}_grid.jsonl.zst` | **Primary source.** Player `inventory` (items incl. `operator` — verified present), `weaponKills` per player (verified: `{"operator": …}` totals exist), `money / loadoutValue / netWorth`, positions, round structure. | Full states (`includesFullState=true`): `games[].teams[].players[]` with `inventory.items[]`, `weaponKills`, `loadoutValue`, `position`. Partial states: `actor.state.game` mini-state (`money`, `loadoutValue`, `weaponKills`, `position`, `kills`). |
| `Data/val-ability-supplements/{seriesId}.jsonl.zst` | **Position goldmine for holders:** precise 3D position + aim `view` + velocity whenever the holder casts *any* ability that round, interpolated to the cast moment. | `player_id`, `occurred_at`, `ability`, `interpolated.position/view`, `quality` |
| `Data/val/series.csv` | Index of 857 series (event, date, teams). Pick matches here. | `series_id`, `event`, `scheduled_start`, `teams` |
| `Data/meta/games.csv` | Map, patch, winner, `session`, `session_valid` per game — your round denominators and validity filter. | `series_id`, `game_id`, `map`, `patch`, `session_valid` |
| `Data/meta/rosters.csv` | Player → agent per game, team, side. Attributes Operator rounds to agents (Jett vs Chamber vs flex). | `player_id`, `character_name`, `team_id`, `side` |
| `Data/meta/players.csv` / `teams.csv` | Names, team history, first/last seen. Join/display on IDs, names are labels. | `player_id`, `name`, `team_id` |

### Critical data realities (verified by inspecting real feeds)
- **There are no purchase events** in the sampled feed (31 event types; buys are not events). `player-pickedUp-item` only ever carries the Spike. **Possession must be derived from state snapshots**, not purchase logs — see §3.
- Weapon attribution for kills lives in cumulative `weaponKills` dicts (per player in partial `game` state, per team/player in full states). Diff consecutive snapshots or read round-end segments (`games[].segments[]` rounds carry per-round `weaponKills`, kills, money).
- Positions arrive at event moments: full states at structural moments (round/freeze/bomb events), partial player `position` on kill/damage/ability events, and supplement casts. You get a *sampled* position trail per round — design buckets around that, don't claim continuous tracking.
- Round timing: segments are `round-1`, `round-2`, … with `startedAt`; freeze window is delimited by `round-started-freezetime` → `round-ended-freezetime` events. Define **t0 = freeze end** (action start) and state it in the UI.

Docs: `Data/README.md` § *The GRID event format* + *Recipes*; `Data/val-ability-supplements/README.md` for cast-position quality.

## 3. Core algorithm: deriving Operator possession per round

Per series, stream the feed once and build a round table:

1. **Round boundaries:** track `game-started-round` / segment `startedAt`, `round-started-freezetime`, `round-ended-freezetime`, `team-won-round`. Assign every event/position sample a `round_no` and `t = occurredAt − freeze_end`.
2. **Possession snapshots:** from every full state, record each player's `inventory.items` IDs. A player "holds Operator in round R" if `operator` appears in their inventory at the round-start/freeze snapshots of R. Carry the snapshot forward within the round; a mid-round drop/pickup shows up at the next snapshot (label possession as snapshot-based in methodology).
   - Cross-checks: `loadoutValue` jump (Operator costs 4,700 — a ≥4,700 loadout spike corroborates), and `weaponKills.operator > 0` that round.
3. **Holder attribution:** join `(game_id, player_id)` → `rosters.csv` for agent + team + side that game (agents change per map — never cache agent per series).
4. **Position samples per holder-round:** merge (a) full-state positions, (b) partial-state `position` from kill/damage events by that player, (c) supplement cast positions+`view` for that player that round (filter `quality="ok"` for headline; note 1 Hz low-rate Americas 2025 series).
5. **Invalid-data hygiene:** `session_valid == True` only; drop rolled-back games (`series-!started-game`); series `2855902` is empty — skip; two-session files (`2855006`, `2890336`) process per session.

Cache the derived round table in a local DuckDB/SQLite under `work/` (**gitignored, never commit** — it is derived from licensed data).

## 4. Profiling metrics (keep them explainable)

| Metric | Definition | Output |
|---|---|---|
| Op buy rate | Rounds with any team Operator ÷ team rounds (by map, side, patch) | % + count |
| Holder concentration | Share of team Op rounds by player/agent; transitions holder→holder next round | Bar/donut + "shift" matrix |
| Setup zones | Holder position samples binned over `map.bounds`, split 0–20s / 20–40s / 40s+ | Heatmaps per bucket |
| Aggression proxy | Holder early position percentile vs *all defenders'* positions on that map+side that sample (top-quartile toward enemy half = "forward") | % forward rounds — call it a proxy in UI copy |
| Eco context | Holder `loadoutValue`/`money` band that round (full-buy / force / eco — define bands, show them) | Stacked bars |
| After-loss behaviour | Round after holder dies with Op: who holds next, buy rate change | Small table |
| Lethality (context only) | `weaponKills.operator` per Op round for holder | Number, with N |

Odin: same pipeline with weapon id `odin` as toggle — Devpost names it alongside Operator.

## 5. Build steps

### Phase 0 — Setup (Day 1 morning)
- Python 3.14 + PyCharm (`from compression import zstd` built-in; fallback `zstandard`). Stream feeds; never load a whole series into memory. Confirm `STL_DATA_DIR` + `val/series.csv`.
- Pick your dev scope: VCT Americas (106 series) + Masters (24) for main-tier signal; all 857 available for GC coverage later.

### Phase 1 — Round/possession extractor (Day 1–2)
- Implement §3 as a tested streamer module (`extract.py`): series → rounds table + position-samples table.
- Unit checks: (i) sampled series — Op rounds found > 0 and holders match `weaponKills.operator` attribution; (ii) round count per game matches `meta/games.csv` + segment counts; (iii) freeze-end t0 ordering (no negative times beyond tolerance).

### Phase 2 — Aggregation (Day 2)
- Precompute per (team, map, side, patch-window): buy rate, holder shares, bucketed zone grids over `map.bounds`, aggression proxy, eco bands.
- Headline generator producing the Devpost-style sentence with evidence: *"X's primary Operator (Player P, Jett) sets up in Zone C7 in 74% of Op defence rounds in the first 20s (31/42 Op rounds, 6 matches)."*

### Phase 3 — UI (Day 2–4)
Recommended: **Streamlit + Plotly** (fastest coach-readable result). PyCharm + DataGrip for the cache.
- **Profile page:** pick team → map → side. Panels: buy-rate trend by patch/date, holder donut, 3 heatmaps (0–20s/20–40s/40s+), eco-context bars, after-loss table.
- **Filters:** team, map, player, agent, side, patch, weapon (Operator/Odin), date/tournament. Evidence chips always visible (rounds, Op rounds, position samples + quality note).
- **Player compare:** two holders' early-setup heatmaps side by side (aggressive vs passive made obvious).
- Map canvas from `map.bounds` normalization (`(x−min)/(max−min)`); no map artwork exists in the data — schematic rectangle is fine, label axes as normalized coords.

### Phase 4 — Anti-strat & self-scout (Day 4–5; Devpost "next level")
- Anti-strat card per opponent: top Op zone + holder + timing → seeded, coach-editable counter text (e.g. "Op camps C7 74% on defence — suggest default pressure to pull rotation / double-entry before committing site").
- Self-scout toggle: `team_id 79` = **Cloud9** (19 series/45 games), `3429` = **Cloud9 GC** — show C9's own Op tendencies/predictability with the identical pipeline.

### Phase 5 — Polish & verification (Day 5–6)
- Hand-verify 3 headline numbers from raw feeds (possession snapshot logic is the main risk — methodology must state "snapshot-derived").
- Cold-start test: fresh clone, set `STL_DATA_DIR`, run extractor on one series, open UI.
- Record 3-minute demo (below).

## 6. Demo script (3 minutes)

1. (0:00) "Every coach asks: who ops, and where do they camp? This answers from data."
2. (0:20) Pick opponent + map; show buy-rate + holder donut ("it's basically a one-player weapon").
3. (0:50) Flip through 0–20s → 20–40s heatmaps; read the auto-generated insight sentence + evidence.
4. (1:40) Player compare: primary vs secondary holder setup difference.
5. (2:20) Eco context: Op mostly on full-buys / forces — what changes after loss.
6. (2:45) Self-scout: Cloud9's own profile.

## 7. JetBrains story (make it real — it's a judging criterion)
- **PyCharm:** extractor, aggregations, UI.
- **DataGrip:** build/inspect the rounds cache; validate denominators against `meta/games.csv`.
- **Junie / JetBrains Air:** scaffold streamer + tests; review diffs. Commit `.idea/` (and `.junie/` if used) — Devpost encourages it as evidence.

## 8. Pitfalls checklist
- ❌ Assuming purchase events exist — possession is snapshot-derived; say so.
- ❌ Claiming continuous positions — you have sampled positions; bucket honestly.
- ❌ Mixing sessions/invalid games into denominators (`session_valid`, two-session files, rollbacks).
- ❌ Agent caching per series — always join per-game rosters.
- ❌ Committing `.zst/.jsonl`/derived DBs — check `git ls-files | grep -Ei '\.(zst|jsonl|parquet|sqlite|duckdb)$'` before pushing.

## 9. Definition of done (MVP)
- [ ] Possession extractor validated against `weaponKills` on sampled series.
- [ ] Buy-rate + holder concentration + time-bucketed setup heatmaps for any team/map/side.
- [ ] Evidence chips (N rounds / N Op rounds) on every number.
- [ ] Self-scout (Cloud9) view.
- [ ] Public repo + LICENSE + 3-min demo + methodology/tooling write-up.
