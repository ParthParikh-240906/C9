# Plan — Utility Placement & Ability Analysis Engine

**Hackathon fit:** Cloud9 x JetBrains *Sky's The Limit 2026*, **Category 1 (VAL/GC)** — featured blueprint #1.
**One-line pitch:** Turn raw GRID ability data into map heatmaps that answer, visually:
*"Opponent X uses Sentinel utility at this spot on Map Y in 60% of defence rounds — here's the evidence (N rounds)."*

That sentence format is straight from the Devpost judging criteria, so build the whole tool around producing it reliably.

---

## 1. What you are building

A coach-facing web app (no chatbot UI — judges explicitly don't want a prompt box) where a coach:

1. Picks an opponent team, map, side, player/agent and ability (filters).
2. Sees a **heatmap on the map** of where that utility was cast/placed, with frequency numbers ("75/100 rounds").
3. Reads **evidence chips**: rounds analyzed, matches analyzed, casts counted, % of rounds.
4. Gets an **anti-strat card**: a plain-English tendency + a suggested Cloud9 response.

Priority order from Devpost: **placeable utility first** (Cypher trapwire/spycam/cage, Killjoy alarmbot/turret, Vyse walls, Chamber trip), then recon, smokes, reactive stall, flashes.

## 2. Data you have (verified against your local `Data/` clone)

Your local data lives in `../Data/` relative to this folder (`../../Data` from inside this folder). It is **gitignored — never commit it**. Point your code at it with an env var:

```python
import os, pathlib
DATA_DIR = pathlib.Path(os.environ.get("STL_DATA_DIR", "../Data"))  # adjust to your clone
```

| Source | What it gives you | Key fields |
|---|---|---|
| `Data/val-ability-supplements/{seriesId}.jsonl.zst` | **The core of this tool.** One row per ability cast: where the caster stood, aim direction, movement, at cast moment. | `series_id`, `game_id`, `grid_event_id`, `in_grid`, `occurred_at`, `player_id`, `ability`, `slot`, `charges_consumed`, `interpolated.position/view/velocity`, `frame_before/after`, `quality` |
| `Data/val/events_{seriesId}_grid.jsonl.zst` | GRID feed. `player-used-ability` events join to the supplement via `events[].id = grid_event_id`. Also gives round boundaries, map name + `map.bounds`, sides, scores. | envelope `occurredAt`, `seriesState` (full only if `includesFullState`), event `actor/target` |
| `Data/val/series.csv` | Index of all 857 VAL series: event, stage, date, teams, feed + supplement paths. Use this to pick matches — never glob blindly. | `series_id`, `event`, `teams`, `ability_supplement` |
| `Data/meta/games.csv` | One row per map: map, patch, winner, scores, session validity. Your filtered local copy is Val-only; on a fresh clone filter `title == "val"`. | `series_id`, `map`, `patch`, `session_valid`, `team1/2_id` |
| `Data/meta/rosters.csv` | Who played which agent, on which side, in which game. Joins supplement `player_id` → agent name. | `series_id`, `game_id`, `player_id`, `character_name`, `team_id`, `side` |
| `Data/meta/characters.csv` | The 29 Val agents (Astra … Yoru, incl. newer ones: Veto, Waylay, Tejo). Character IDs are slugs like `cypher`. | `character_id`, `name`, `games_played` |

Verified scale (one sampled series, EG vs LOUD): **2,018 supplement casts**, 1,859 of them `in_grid=True`, ~92% `quality="ok"`. Slots seen: `ABILITY_1`, `ABILITY_2`, `GRENADE`, `ULTIMATE`, `PASSIVE`.

Docs to read first: `Data/val-ability-supplements/README.md` (schema, quality flags, low-rate caveat) and the "Recipes" section of `Data/README.md` (join recipe included).

## 3. The hard part you must handle honestly: cast position ≠ landing position

GRID records *where the caster stood and aimed*, not where utility lands. Devpost says landing reconstruction is **not required** — but don't fake precision. Handle it per utility class:

| Class | Examples (verify exact IDs in Phase 1) | What to plot |
|---|---|---|
| **Placeable** (priority) | Cypher `trapwire`, `spycam`, `cyber-cage`; Chamber `trademark`; Vyse `razorvine`, `shear`, `arc-rose`; Viper `toxic-screen` | Caster position ≈ placement zone. Label the axis "cast/placement zone". This is accurate enough for trapwire-style setups. |
| **Projectiles** | Sova `recon-bolt`, Raze `paint-shells`, Gekko `misfit`… | **Estimated** landing = `interpolated.position + view × range[ability]`, clipped to `map.bounds`. Show with dashed ring + "estimated" legend. Range table per ability is your own assumption — document it in the UI. |
| **Smokes / targeted zones** | Omen `dark-cover`, Astra `nebula-dissipate`, Viper `poison-cloud`, Brimstone smokes | Estimate like projectiles; label "aim-estimated zone". |
| **Self / movement** | Jett `tailwind`, Chamber `rendezvous`, Raze `blast-pack` | Caster position only; useful context, deprioritize in UI. |

Also use `interpolated.view` (the unit aim vector) to skip the 2D GRID position lag — the supplement README explicitly recommends the interpolated position over GRID's.

### Quality rules (from supplement README)
- MVP: include only `quality == "ok"`; show `gap_exceeded` in a toggle later.
- `in_grid == False` casts (~8%): not in GRID feed — mostly between-round signature abilities. Exclude from headline %, keep available in raw drill-down.
- **Low-rate series:** VCT Americas 2025 (Kickoff/Stage 1/Stage 2) movement sampled at 1 Hz instead of 5 Hz — positions are coarser. Note it in the methodology; optionally filter those events out for precision views.

## 4. Build steps

### Phase 0 — Setup (Day 1 morning)
- Python 3.14 (zstd built in: `from compression import zstd`) in PyCharm; fallback `pip install zstandard` on older Python. Stream files line-by-line — a single feed decompresses to up to ~1 GB, never load whole files into memory.
- Confirm `STL_DATA_DIR` resolves and `val/series.csv` loads. Add `work/` (your local cache) to `.gitignore` — derived extracts must never be committed (license).

### Phase 1 — Ability taxonomy from the data itself (Day 1)
Don't hardcode agent kits from memory. Build the mapping empirically:
1. Load `meta/rosters.csv` → `(game_id, player_id) → character_name`.
2. Stream ~10 supplement files, group distinct `ability` IDs by agent.
3. Classify each ability into: `placeable`, `recon`, `smoke`, `stall`, `flash`, `projectile`, `self`. Save as `taxonomy.json` in your repo (this is *your* code — committable).
4. Sanity-check against known kits (e.g. Cypher → trapwire/spycam/cyber-cage/neural-theft; Astra → stars/nebula-dissipate/gravity-well/nova-pulse).

Cross-check counts: supplement `in_grid` rows per series should match GRID `player-used-ability` count for that series.

### Phase 2 — Ingest & cache (Day 1–2)
- Write a streamer that, per series: reads `series.csv` row → streams supplement (positions) + GRID feed (envelope times, `player-used-ability` events, round starts, full-state map/bounds/sides).
- Merge GRID partial states by ID into latest full state when you need round/side context; never treat missing fields in partial states as deletions. Handle `!` undo events (e.g. `series-!started-game` rollbacks: drop rolled-back `game_id`s).
- Filter at ingest: `session_valid == True` games only (98 of 2,081 Val games are invalid), drop series `2855902` (empty/invalidated, no supplement).
- Output a local cache (DuckDB or SQLite in `work/`, gitignored): one row per cast with `team_id, player_id, player_name, agent, ability, class, slot, map, patch, side, round_no, x, y, quality, est_x, est_y`. Cache per `series_id` so re-runs are instant. **Never commit this cache.**

### Phase 3 — Aggregation (Day 2)
- Denominator discipline: frequency = **rounds with ≥1 cast in zone ÷ total rounds analyzed** for that filter set (e.g. opponent's defence rounds on that map). This is the "75/100 rounds" number judges want.
- Bin positions over `map.bounds` into a grid (e.g. 48×36 cells) per map; optionally KDE-smooth for the pretty heatmap, always show raw counts on hover.
- Precompute the headline insight generator: top zone per (team, map, side, ability) → `"Team X placed trapwire in Zone C7 on Haven defence in 62% of rounds (38/61 rounds, 4 matches)"`.

### Phase 4 — UI (Day 2–4)
Recommended stack: **Streamlit + Plotly** (fastest to coach-friendly). PyCharm + DataGrip for the cache DB.
- **Map canvas:** you have no map images in the data — plot on the `map.bounds` rectangle with site labels omitted, or draw a simple schematic. Normalize: `u = (x-min_x)/(max_x-min_x)`. Heatmap layer + scatter toggle for individual casts.
- **Filters (all required by Devpost):** opponent team, map, player, agent, ability/class, side, patch, tournament/event, date range.
- **Evidence chips** always visible: matches, rounds, casts, quality filter state.
- **Drill-down list:** click a zone → table of example casts (match, round, player, timestamp) so a coach can VOD-check in seconds.
- **Anti-strat card:** rule-based template per class, e.g. placeable-heavy zone → "Most-used trapwire zone vs our A-default. Suggested counter: [coach-editable text seeded with 'clear with recon/info before committing', plus the 3 most common trapwire coordinates]." Keep it coach-editable — honesty beats fake AI answers.

### Phase 5 — Self-scouting toggle (Day 4–5, the "next level" Devpost asks for)
- Same pipeline, filter `team_id == 79` (**Cloud9**, 19 series / 45 games in meta) or `3429` (**Cloud9 GC**).
- "Predictability" view: your own top zones shown side-by-side with opponent defaults on the same map.

### Phase 6 — Polish & verification (Day 5–6)
- Reconcile: every headline % must be reproducible from the cast table + round denominator. Spot-check 3 insights by hand against raw files.
- Test with a fresh-clone mindset: `Data/` absent until the user sets `STL_DATA_DIR` (README instructions in your repo root).
- Record the 3-minute demo (below).

## 5. Demo script (3 minutes, judge-shaped)

1. (0:00) "Coaches scrub VODs for hours to find where Cypher wire goes. This does it from data."
2. (0:20) Pick opponent = a VCT Americas team, map = Haven, side = Defence, class = Placeable.
3. (0:50) Show heatmap + headline insight sentence with evidence chips.
4. (1:30) Switch ability → trapwire; click top zone → example rounds list.
5. (2:10) Flip patch filter to latest patch → numbers update (proves dynamic filtering).
6. (2:40) Self-scout toggle: Cloud9's own most predictable zone.

## 6. JetBrains story (judging criterion — real, not decorative)
- **PyCharm:** primary IDE; zstd streaming, taxonomy builder, tests.
- **DataGrip:** inspect the DuckDB/SQLite cache and `meta/` CSV joins while debugging denominators.
- **Junie / JetBrains Air:** scaffold the streamer + taxonomy script; review diffs. Keep `.idea/` (and `.junie/` if created) committed as evidence — Devpost encourages this.

## 7. Pitfalls checklist
- ❌ Committing any `.zst`, `.jsonl`, CSV extracts, or the `work/` DB — license violation (Data README: "Keep the data out of your project repo"). Run `git ls-files | grep -Ei '\.(zst|jsonl|parquet|sqlite|duckdb)$'` before every push.
- ❌ Treating cast position as exact landing spot for projectiles — label estimates.
- ❌ Counting invalid sessions / rolled-back games into denominators.
- ❌ Joining on names — team/player names change; join on IDs (`meta/teams.csv` `other_names` exists for display).
- ❌ Loading whole feeds into memory — stream.

## 8. Definition of done (MVP)
- [ ] Filters: team, map, side, agent, ability, patch all working.
- [ ] At least one placeable-utility heatmap with a correct, evidence-backed headline insight.
- [ ] Cast-level drill-down (click zone → VOD-checkable examples).
- [ ] Self-scout toggle for Cloud9.
- [ ] Public repo + LICENSE + 3-min demo video + methodology/tooling write-up (Devpost global requirements).
