# C9 Tactical Scouting — Frontend

Plain HTML/CSS/JS (no build step). **Cloud9 theme** — black / white / Cloud9 blue (`#00aeef`),
sky wallpaper (`assets/wallpaper-sky.svg`), cloud-of-9s logo (`assets/c9-logo.svg`), drifting clouds,
rising sparks, intro splash, scroll-reveal, 3D card tilt, animated counters (`js/c9-theme.js`).
The CSS variable `--red` is kept for compatibility but now holds the blue accent.
Animations respect `prefers-reduced-motion`.

## Run it (UI review)

```bash
cd frontend
python3 -m http.server 8080
# open http://localhost:8080
```

Serving over HTTP matters: the linked data-folder path is kept in `localStorage`
and passed between pages (works reliably on `localhost`, flaky on `file://`).

## Flow

1. **Home (`index.html`)** — **Step 1 is compulsory:** click **Choose Data Folder…** —
   it opens the native Finder/Explorer folder picker; select your local GRID data
   clone (must contain `val/`, `meta/`, `val-ability-supplements/`). The picker first
   asks the Python backend to open the OS dialog (`/api/pick-folder`, returns the true
   absolute path); with no backend running yet it falls back to the browser directory
   picker and validates the layout from relative paths. Typing a path manually remains
   available under “Advanced” as a fallback. The 3 tool cards stay locked until a folder
   is linked; the selection is stored locally and propagated to every tool page.
2. **Choose a tool** — Utility Engine / Operator Profiler / Scouting Report.
3. **On each tool page** — select the required filters (required fields are validated
   with highlighting + focus), then press **Run**. The page calls the backend and
   renders results; until the backend runs it shows clearly-badged **demo** results.

## Pages

| Page | Tool | Demo results include |
|---|---|---|
| `utility/` | Utility Placement & Ability Analysis Engine | Insight sentence, evidence chips, hoverable heatmap, top-zone bars/table, anti-strat card |
| `operator/` | Operator Tendency and Sniper Profiler | Buy-rate/holder stats, possession bars, 0–20s/20–40s/40s+ heatmaps, eco + after-loss panels |
| `scout/` | Automated Pro Tier Tactical Scouting Tool | Full report preview: map pool, comps/pools, utility + Operator headlines, economy, self-scout diff |

Filters are pre-filled with real option values from the local data clone
(teams, 13 maps, 29 agents, patches 10.x–13.x, events). The backend will populate
player lists per team dynamically.

## Backend contract (next step — Python)

The frontend already calls these endpoints (`js/shared.js`, base overridable via
`localStorage.c9_api_base`, default `http://localhost:8000`). Each call fails fast
(1.5 s timeout) so demo mode never hangs the UI.

```
POST /api/pick-folder    {}         -> { path }  (opens the native OS folder dialog server-side; no client timeout)
POST /api/validate-data  { path }   -> { ok, layout, seriesCount }
POST /api/utility        { dataPath, team, map, side, agent, abilityClass, ability, player, patch, event, range, minRounds, qualityOkOnly }
POST /api/operator       { dataPath, team, map, side, weapon, player, agent, patch, eco, buckets[] }
POST /api/scout          { dataPath, team, tier, mapFocus, patchWindow, formWindow, compare, modules[] }
```

Backend implementation rules (from each project's `plan.md` in the repo root folders):

- **Python 3.14**, streaming reads only (`compression.zstd` / `zstandard`) — never load a whole series into memory.
- **Least time complexity:** single-pass **O(n)** per file extractors (one pass over envelopes/casts),
  hash-map joins O(1) per row, meta-first answers where possible, per-`series_id` caching so
  repeat reports are O(1) lookups. No nested scans over the corpus.
- Derived caches go to a local gitignored `work/` dir — **never committed** (GRID license).
