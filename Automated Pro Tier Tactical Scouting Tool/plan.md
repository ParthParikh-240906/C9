# Plan — Automated Pro Tier Tactical Scouting Tool

**Hackathon fit:** Cloud9 x JetBrains *Sky's The Limit 2026*, **Category 1 (VAL/GC)** — your own pro-tier scouting innovation, combining both featured blueprints into one product.
**One-line pitch:** Paste an opponent → get a complete, evidence-backed scouting report: map pool, agent pools, utility tendencies, Operator profile, and anti-strat cards — in one click, no VOD scrubbing.

Devpost explicitly allows combining the Utility Placement & Ability Analysis Engine and the Operator Tendency & Sniper Profiler, or building your own innovation. This folder is that combined product: the other two folders are its deep-dive engines; this tool is the automated report workflow coaches actually use before a match.

---

## 1. What you are building

A single app with one job: **generate a pre-match scouting report for a chosen opponent** (and a self-scout report for Cloud9). Visual-first (Devpost: no chatbot prompt format), every claim carrying evidence (sample size, rounds/matches analyzed).

Report sections:

1. **Snapshot** — recent form, map pool & side splits, head-to-head vs Cloud9.
2. **Compositions** — agent pools per player, most-played comps per map.
3. **Utility tendencies** — top placeable-utility zones (engine from folder 1).
4. **Operator profile** — who ops, buy rate, early-round setup zones (engine from folder 2).
5. **Anti-strat cards** — data-backed suggested responses per map/system.
6. **Self-scout diff** — Cloud9's own tendencies vs opponent defaults; predictability flags.

Plus global filters: patch window, date range, tournament tier, valid-sessions-only (default on), side.

## 2. Data you have (verified against your local `Data/` clone)

Local path convention: `../Data/` from repo root (`../../../Data` from this folder). **Gitignored — never commit derived data.** Code reads:

```python
DATA_DIR = pathlib.Path(os.environ.get("STL_DATA_DIR", "../Data"))
```

Corpus (Val-only local clone): **857 series, 2,081 games, 13 maps** (Haven 419 … Summit 3), patches 10.x–13.x, 160 teams, 820 players, 29 agents. Cloud9 = team_id `79` (19 series, 45 games); Cloud9 GC = `3429`. VCT Americas = 106 series, Masters = 24, Game Changers = 727.

| Layer | Source | Use in this tool |
|---|---|---|
| **Meta (instant, no feed opening)** | `Data/meta/games.csv` (2,081 rows), `rosters.csv` (20,878 Val rows), `players.csv`, `teams.csv`, `characters.csv`, `tournaments.csv`; `Data/val/series.csv` (857 rows) | Map pool, side win%, comps, agent pools, H2H, form, patch/date filtering. Answers most report questions in milliseconds — **index first**, per `Data/AGENTS.md`. |
| **GRID feeds (deep-dive)** | `Data/val/events_{seriesId}_grid.jsonl.zst` (~1 MB compressed per series, up to ~1 GB decompressed — always stream) | Round/economy/weapon/position aggregates for a *chosen opponent's* series only. |
| **Ability supplement** | `Data/val-ability-supplements/{seriesId}.jsonl.zst` (856 files; `2855902` has none) | Precise cast position/aim for utility module: `grid_event_id`, `ability`, `interpolated.position/view`, `quality`, `in_grid`. `Data/val-ability-supplements/README.md` is the schema. |

Feed facts you must respect (verified in real files):
- Envelope per line; event `type = "{actor}-{action}-{target}"`; `seriesState` complete only if `includesFullState` — merge partials by ID, missing ≠ deleted; handle `!` undo events (rollbacks).
- No purchase events: weapon possession from inventory snapshots in full states; `weaponKills`, `money/loadoutValue/netWorth` in player states; round segments `round-N` with `startedAt`; freeze via `round-started/ended-freezetime`.
- `session_valid=False` for 98 games — exclude by default. Two-session files: `2855006`, `2890336`. Series `2855902` empty/invalidated.
- Team/player identity = IDs (names change; `meta/teams.csv` lists `other_names`).

## 3. Architecture (build this, in this order)

```
meta CSVs ──► instant report queries (pandas/sqlite in-memory)
feeds+supplements ──► per-series extractors ──► local DuckDB cache in work/ (GITIGNORED)
                                                   │
UI (Streamlit) ──► filters ──► cached aggregates ──► report page + one-pager export
```

- **Shared extractors:** reuse folder 1 (cast table) and folder 2 (rounds/possession table) extractors as importable modules — one cache, two engines, three products.
- **Cache keying:** aggregates keyed by `series_id`; extractor run once per series, reused by every report. Cache/DB/extracts live in `work/` and are **never committed** (license: derived data counts as data).
- **Stack:** Python 3.14 (built-in `compression.zstd`), PyCharm, DataGrip for cache/meta inspection, Streamlit + Plotly for UI. Optional export: HTML one-pager (print-friendly) — PDF via browser print is enough for hackathon.

## 4. Build steps

### Phase 0 — Setup & scope (Day 1 morning)
- Repo layout: this folder holds the app; `plan.md` (this file) + later `src/`, `extractors/`. Confirm `STL_DATA_DIR` + `series.csv` load.
- Dev scope: VCT Americas + Masters (130 series) for signal density; GC data supported by same code paths (Cloud9 GC self-scout uses it).

### Phase 1 — Meta-first report (Day 1–2) ← your instant MVP
No `.zst` reading yet. From `meta/` alone deliver:
- **Map pool:** games played, win% by side, attack/defence round-split from scores, last-played date; patch-window filter (e.g. current patch only vs all).
- **Agent pools:** per player (rosters): games per agent, role-ish grouping by agent pick patterns; per map comp frequency (exact 5-agent sets, top 5).
- **Form & H2H:** last N series results; all meetings vs Cloud9 (team_id 79) with map scores from `games.csv`.
- All figures with denominators ("14 maps, 9–5 on Haven defence, patch ≥11.00, valid sessions only").

### Phase 2 — Feed aggregates on demand (Day 2–3)
When a coach picks opponent (+ optional map), run/lookup cached extractors for *that team's* series only:
- **Round economy curves:** team money/loadout per round from full states (sum players) — eco/force tendencies, post-loss buy behaviour.
- **Side/round outcomes:** round win% by side & half, plant/defuse event rates (`player-completed-plantBomb/defuseBomb` positions → site zones once you define coarse map zones from `map.bounds`).
- Keep Phase-2 scope tight: economy + round outcomes. Everything else comes from the two engines below.

### Phase 3 — Plug in the two engines (Day 3–4)
- **Utility module (folder 1):** top placeable zones per map/side with % of rounds + evidence; heatmap thumbnail in report; cast→landing honesty labels (cast/placement zone vs aim-estimated).
- **Operator module (folder 2):** buy rate, primary holder, 0–20s setup heatmap, eco context.
- To avoid rebuilding: if you build folders 1–2 first, import their extractors/aggregates; if this tool is your *only* submission, implement minimal versions of both (placeable-only utility; possession + early-bucket heatmap) inside Phase 3 directly.

### Phase 4 — Anti-strat cards + self-scout diff (Day 4–5)
- **Rule-based cards** (seeded templates, coach-editable in UI): e.g. *"Opponent X wires C7 in 62% of Haven defence rounds (38/61). Suggested: default info → trap-clear utility before exec; their B-side is smoke-heavy → mid-round re-take timing…"* Templates per system (trapwire zone, Op camp, smoke-heavy site, force-buy tendency). No fake-AI specificity — every number in a card must trace to an aggregate.
- **Self-scout:** same report for Cloud9 (79) / Cloud9 GC (3429); diff view flags your most-used zones/holders vs opponent most-played defaults — the "are we predictable?" panel Devpost calls out.

### Phase 5 — Export, polish, demo (Day 5–6)
- **One-click report export:** single-page HTML (printable) — this is what a coach forwards in a prep chat. Screenshots for Devpost gallery.
- Cold-start test exactly as a judge would: clone data repo separately, set `STL_DATA_DIR`, run one opponent report end-to-end.
- Record 3-min demo (below); write methodology + JetBrains tooling sections (Devpost-required).

## 5. Demo script (3 minutes)

1. (0:00) "Pre-match prep is hours of VOD. Watch it become one click."
2. (0:15) Pick opponent (a VCT Americas team) → instant meta report: map pool, comps, H2H vs Cloud9.
3. (0:50) Scroll: utility heatmaps + top-zone insights with evidence chips.
4. (1:30) Operator panel: primary holder, buy rate, 0–20s camp zone.
5. (2:00) Anti-strat cards for their best map.
6. (2:30) Self-scout toggle → Cloud9's own predictable tendencies flagged.
7. (2:50) Export one-pager. Close on "judges get the same report from the public repo + data clone instructions."

## 6. JetBrains story (judging criterion — make it genuine)
- **PyCharm:** app + extractors + tests.
- **DataGrip:** meta joins, cache schema, denominator debugging.
- **Junie / JetBrains Air:** scaffold extractors/report templates; review diffs. Commit `.idea/` (+ `.junie/` if used) as evidence per Devpost encouragement.

## 7. Risks & mitigations
| Risk | Mitigation |
|---|---|
| Feed processing too slow for "instant" feel | Meta-first design; per-series cache; deep-dive only for chosen opponent |
| Denominator bugs (invalid sessions, rollbacks, 2-session files) | `session_valid` filter default-on; per-session processing; reconcile round counts vs `games.csv` in tests |
| Over-claiming precision (landing spots, continuous positions) | Label estimates; snapshot/sampled language in methodology + UI footnotes |
| Scope creep (16 report ideas, 3 days left) | Phase 1 alone is a submittable MVP; engines plug in incrementally |
| License slip (derived DB/images committed) | `work/` + `*.duckdb/*.sqlite/*.parquet/*.jsonl/*.zst` in `.gitignore`; pre-push `git ls-files` grep check |

## 8. Definition of done (MVP → stretch)
- [ ] **MVP:** opponent picker → meta report (map pool, comps, pools, H2H) with evidence + valid-session filtering.
- [ ] **Core:** utility top-zones + Operator profile embedded; economy/round aggregates cached per series.
- [ ] **Stretch:** anti-strat cards, Cloud9 self-scout diff, one-pager export.
- [ ] Public repo + LICENSE + `STL_DATA_DIR` setup docs + 3-min demo + methodology/tooling write-up.
