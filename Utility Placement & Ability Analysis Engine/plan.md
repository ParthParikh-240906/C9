# Plan — Utility Placement & Ability Analysis Engine

**Hackathon fit:** Cloud9 x JetBrains *Sky's The Limit 2026*, **Category 1 (VAL/GC)** — featured blueprint #1.
**One-line pitch:** Map exactly where an opponent *deploys* their sentinel utility — and answer, visually:
*"Opponent X puts their trapwire in this setup on Map Y in 62% of defence rounds — here's the evidence (38/61 rounds)."*

That sentence format is straight from the Devpost judging criteria, so build the whole tool around producing it reliably.

---

## 1. Scope decision: PLACEABLE ONLY

This engine analyses **placeable utility only** — abilities whose device ends up deployed at/near where the caster stood when casting it, so the supplement's interpolated cast position is a trustworthy "placement zone".

Devpost's own priority list agrees: *"Priority should be given to 'Placeable' utility (e.g., Cypher trapwires, Killjoy alarm bots, Vyse walls, Chamber trips)."*

### Explicitly out of scope (and why)

| Class | Decision | Reason |
|---|---|---|
| **Projectiles** (recon bolt, paint shells, shock bolt, frag-ment, guided salvo…) | ❌ Excluded | Landing spot depends on the *throw type* — normal throw, jump throw, and momentum jump-throw all land differently from the same cast spot. Cast position + aim vector cannot determine the landing with coach-grade reliability. Estimating would manufacture false precision. |
| **Smokes / targeted zones** (dark cover, nebula, sky smoke, poison cloud orb, Astra stars…) | ❌ Excluded | These can be targeted *anywhere on the whole map* (sky/targeting UI). Caster position is not the smoke position, and aim direction gives no distance. Plotting caster spots would actively mislead a coach. |
| **Self-movement** (Jett dash, Raze blast-pack, Gekko abilities…) | ❌ Excluded | Destinations are freeform/unpredictable — the cast spot tells a coach nothing about where the player ends up. |
| **Chamber `rendezvous`** (the one self-movement exception: teleports *to a fixed anchor*) | ⏸ Stretch only | The anchor is a placed location, so rendezvous casts might reveal anchor setups. But which position the supplement records at teleport-cast (departure vs arrival) must be validated first. Not in MVP. |
| **Replay/ult-on-target** (Cypher neural-theft, etc.) | ❌ Excluded | Target-determined, not placement-determined. |

Everything below — taxonomy, extractor, aggregation, API, UI — serves the placeable class only.

## 2. What "placeable" means in this data (classification criteria)

Include an ability ID **iff** the device is deployed at the spot the player intends, **within placement range of the caster at cast time** — the player does *not* need to be standing next to a wall; most placeables can be deployed a few metres away (e.g. trapwire across a doorway from just inside it, camera stuck to a wall across a small gap). What matters is that the final device position is determined by the caster's deployment *near their cast position*, not by a long flight, sky-targeting, or self-movement. Exclude anything thrown through the air over distance, targeted via map/sky UI anywhere on the map, or self-locating.

Starting hypothesis (verify every ID empirically in Phase 1 — do not trust memory):

| Agent | ✅ Include (deployed at caster) | ❌ Exclude (thrown / targeted / self) |
|---|---|---|
| Cypher | `trapwire`, `spycam`, `cyber-cage` (short toss to ground in front — still a placement zone) | `neural-theft` |
| Killjoy | `alarmbot`, `turret` | `nanoswarm` (thrown), `lockdown` (ult zone) |
| Chamber | `trademark` | `headhunter`, `rendezvous` (stretch, see §1) |
| Vyse | `shear` (wall placed at a doorway near caster) | `razorvine`, `arc-rose` (thrown devices), `steel-garden` |
| Viper | `toxic-screen` (emitter deployed near caster — plot the *emitter* zone, label it) | `poison-cloud` (orb targeted/thrown), `snake-bite`, `viper's-pit` |
| Deadlock | `sonic-sensor` (placed on a wall near caster; ID verified via taxonomy builder) | `gravnet`, `barrier-mesh` (thrown orbs) |
| Everyone else | — | Throws/targets/self-moves (Sova, Raze, Omen, Astra, Brimstone, Sage, Breach, Skye, KAY/O, Fade, Gekko, Harbor, Clove, Iso, Neon, Yoru, Tejo, Phoenix, Jett, Reyna, Waylay, Veto…) |

Accuracy note for coaching honesty: interpolated cast position = *where the player stood while deploying*, and the device itself lands within placement range of that spot (often 0–4 m away, e.g. wire attached across a choke the player is standing just inside). That's zone-accurate for setup analysis — exactly the granularity coaches work at ("A-link wire", "B-main cam") — but it is **not** the device's exact pixel. UI copy must say **"deployment zone"**, never "exact device location". Clustering radius (~4 m) absorbs this placement-range offset by design.

## 3. Data you have (verified against the local `Data/` clone)

Local data: `../Data/` from repo root (`../../Data` from this folder). **Gitignored — never commit it.** Code reads:

```python
DATA_DIR = pathlib.Path(os.environ.get("STL_DATA_DIR", "../Data"))
```

| Source | Role for this engine | Key fields |
|---|---|---|
| `Data/val-ability-supplements/{seriesId}.jsonl.zst` | **Core source.** Precise cast position/aim/movement per cast. | `series_id`, `game_id`, `grid_event_id`, `in_grid`, `occurred_at`, `player_id`, `ability`, `slot`, `charges_consumed`, `interpolated.position/view/velocity`, `quality` |
| `Data/val/events_{seriesId}_grid.jsonl.zst` | Join target (`player-used-ability`, `events[].id = grid_event_id`); round boundaries, map + `map.bounds`, sides. | envelope `occurredAt`; `seriesState` full only if `includesFullState` |
| `Data/val/series.csv` | Index of 857 series — pick matches here, never glob blindly. | `series_id`, `event`, `teams`, `ability_supplement` |
| `Data/meta/games.csv` | Map, patch, `session_valid` per game — round denominators + validity filter. | `series_id`, `game_id`, `map`, `patch`, `session_valid` |
| `Data/meta/rosters.csv` | `(game_id, player_id)` → agent/team/side. Attributes casts to agents. | `player_id`, `character_name`, `team_id`, `side` |
| `Data/meta/characters.csv` | 29 agents, IDs are slugs (`cypher`…). | `character_id`, `name` |

Verified scale (EG vs LOUD sample series): 2,018 supplement casts, 1,859 `in_grid=True`, ~92% `quality="ok"`.
Docs: `Data/val-ability-supplements/README.md`, `Data/README.md` Recipes (join recipe included).

Quality rules: MVP includes `quality == "ok"` only; `in_grid == False` casts excluded from headline %;
VCT Americas 2025 series are 1 Hz low-rate (coarser positions — note in methodology).

## 4. How we showcase placeable setups to coaches (the core design)

**Recommendation: Setup Map = heatmap + discrete setup clusters + linked setup cards.** Pure heatmap alone smears distinct setups together; pure scatter is unreadable. Coaches think in *setups* ("their A-link nest"), so the primary unit is the **setup cluster**, with heat underneath for texture.

### The view (per team + map + side + ability filter set)

1. **Map canvas** — schematic plot over the map's true `map.bounds` (normalized `u=(x-min)/(max-min)`), site blocks labelled A / Mid / B. No official map artwork exists in the data (and Riot map images in a public repo are an IP risk) — schematic zones are safe and read clearly.
2. **Heat layer** — binned cast density (48×36 grid, lightly smoothed). Answers "where is this used at all?"
3. **Setup clusters (the headline feature)** — cluster cast positions per map+side (DBSCAN, eps ≈ 400 cm ≈ 4 m, tuned after inspecting spread; trapwire setups on the same wall belong together, different sites don't). Each cluster = one named **setup**, drawn as a pinned marker at its centroid with its round-frequency ("62%"). Answers "what are their actual setups?"
4. **Setup cards (beside the map, click ↔ highlight both ways)** — per setup: % of rounds, rounds hit/total, cast count, which players deploy it, example rounds (match, round #, timestamp) for instant VOD checks. Clicking a card highlights its cluster; clicking a cluster highlights its card.
5. **Scatter toggle** — every individual cast as a faint dot (audit view: "show me the raw evidence").
6. **Layer/compare toggles** —
   - *Multi-ability overlay:* trapwire + spycam + cage on the same map = the full sentinel "nest" view coaches actually prep against.
   - *Player split:* primary sentinel vs anyone-else setups.
   - *Patch/date sparkline:* is this setup new this patch or a season-long habit?
   - *Self-scout compare:* Cloud9's own setups (team_id `79`, GC `3429`) side-by-side with the opponent's on the same map.

### Aggregation rules

- Frequency = **rounds with ≥1 cast of the ability inside the cluster ÷ total rounds analysed** (valid sessions, that team+map+side). Multiple casts in a round count once per round.
- Every number carries evidence: matches, rounds, casts, quality filter state.
- Headline generator emits the Devpost-shaped sentence from the top cluster.

## 5. Backend build (Python, local-first — FastAPI)

Architecture decided: **Python 3.14 + FastAPI** serving the existing `frontend/` (single origin, `localhost:8000`). Judges clone the repo + data repo and run one command. Streaming single-pass extractors (**O(n)** per file, hash joins), per-series cache in gitignored `work/`.

### Phase 0 — Taxonomy builder (Day 1)
1. Join `rosters.csv` `(game_id, player_id) → character_name`; stream ~10 supplements; list distinct ability IDs per agent.
2. Apply §2 criteria; write `taxonomy.json` (agent → included placeable IDs) — hand-review the table, commit it (it's our code).
3. Reconcile counts: supplement `in_grid` rows ≈ GRID `player-used-ability` count per sampled series.

### Phase 1 — Extractor + cache (Day 1–2)
Per series (from `series.csv`): stream supplement + GRID feed once.
- Keep only placeable abilities (`taxonomy.json`), `quality == "ok"`, `in_grid == True`.
- Round context from GRID: round number, freeze-end t0, side; map + `map.bounds` from full states. Merge partial states by ID; drop rolled-back games (`series-!started-game`); `session_valid` games only; skip `2855902`.
- Cache row per cast in local DuckDB/SQLite `work/` (gitignored): `series_id, game_id, round_no, t_sec, team_id, player_id, player_name, agent, ability, map, patch, event, side, x, y, occurred_at`. Keyed by `series_id` — re-runs are O(1) lookups. **Never commit the cache.**

### Phase 2 — Aggregation API (Day 2)
`POST /api/utility` (payload already defined by the frontend) returns:
```json
{
  "insight": "… headline sentence …",
  "evidence": { "matches": 0, "rounds": 0, "casts": 0, "topZonePct": 0 },
  "bounds": { "minX": 0, "minY": 0, "maxX": 0, "maxY": 0 },
  "grid": { "cols": 48, "rows": 36, "values": [[…]] },
  "setups": [ { "id": 1, "cx": 0.0, "cy": 0.0, "pct": 62, "roundsHit": 38, "roundsTotal": 61,
               "casts": 41, "players": [{"name": "…", "casts": 0}], "examples": [{"seriesId": "…", "round": 0, "at": "…"}] } ],
  "points": [[0.0, 0.0], …],
  "antiStrat": "… coach-editable template seeded with top setup …"
}
```
Clustering (DBSCAN) runs at query time over the filtered cached casts — cheap at this scale; grid binning for the heat layer.

### Phase 3 — Frontend wiring (Day 2–3)
- FastAPI serves `frontend/`; `POST /api/pick-folder` opens the native OS dialog (tkinter / `osascript` on macOS) returning the true absolute path; `POST /api/validate-data` checks layout and can return real series/map counts.
- Replace the utility page's seeded demo renderer with the API response: heat grid + setup pins/cards (bidirectional highlight) + scatter toggle + multi-ability overlay. Demo fallback stays for the cloud preview link.

### Phase 4 — Self-scout + polish (Day 4–5)
- Self-scout = same query with `team_id 79 / 3429`; compare mode overlays both teams' setups.
- Verify 3 headline numbers by hand from raw files; test from a clean clone/venv (judge mindset); record demo.

## 6. Demo script (3 minutes)

1. (0:00) "Coaches scrub VODs for hours to find where the trapwire goes. This maps every setup from data."
2. (0:20) Opponent + Haven + Defence + `trapwire` → Setup Map loads.
3. (0:50) Read the headline insight + evidence chips; point at Setup #1 pin (62%).
4. (1:30) Click Setup #1 card → cluster highlights → example rounds → "that's your VOD queue, deduplicated."
5. (2:10) Toggle spycam overlay → the full nest appears. Flip patch filter → numbers update.
6. (2:40) Self-scout: Cloud9's own most predictable setup.

## 7. JetBrains story
- **PyCharm:** extractor, taxonomy builder, FastAPI app, tests.
- **DataGrip:** inspect cache + meta joins while debugging denominators/clusters.
- **Junie / Air:** scaffold streamer/API; review diffs. Keep `.idea/` committed.

## 8. Pitfalls checklist
- ❌ Estimating landings for thrown/targeted abilities — out of scope by design (§1); never plot caster spots as if they were smoke/projectile locations.
- ❌ Calling cast position the "exact device location" — it's the deployment zone; label it so.
- ❌ Committing `.zst/.jsonl`/DB caches/CSV extracts (license) — pre-push `git ls-files | grep -Ei '\.(zst|jsonl|parquet|sqlite|duckdb)$'` must be empty.
- ❌ Invalid sessions / rolled-back games in denominators; joining on names instead of IDs; loading whole feeds into memory.

## 9. Definition of done (MVP)
- [ ] `taxonomy.json` built from data joins; placeable-only filtering everywhere.
- [ ] Extractor + cache produce cast rows with round/side/map context.
- [ ] `/api/utility` returns insight + evidence + grid + setup clusters + examples.
- [ ] Setup Map wired: heat + pins + cards (click↔highlight) + scatter + overlay toggles.
- [ ] Self-scout compare (Cloud9 / Cloud9 GC).
- [ ] Clean-clone run test + 3-min demo video + methodology/tooling write-up.
