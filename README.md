# C9 — Sky's The Limit 2026 Hackathon Projects

**Cloud9 x JetBrains: Sky's The Limit Hackathon 2026** — Category 1 (VAL/GC): VALORANT Tactical Scouting, Utility Placement & Operator Profiler.

Three projects, one repo. Each folder contains a `plan.md` with the full build guide (data sources, algorithms, phases, demo script) for that tool:

| # | Project | Blueprint |
|---|---|---|
| 1 | [Utility Placement & Ability Analysis Engine](Utility%20Placement%20&%20Ability%20Analysis%20Engine/plan.md) | Utility heatmaps from GRID + ability-supplement cast positions |
| 2 | [Operator Tendency and Sniper Profiler](Operator%20Tendency%20and%20Sniper%20Profiler/plan.md) | Operator possession, holders, and round-time setup profiling |
| 3 | [Automated Pro Tier Tactical Scouting Tool](Automated%20Pro%20Tier%20Tactical%20Scouting%20Tool/plan.md) | One-click opponent scouting report combining both engines (own innovation) |

## Data setup (required — data is NOT in this repo)

The GRID data is proprietary and licensed only for the hackathon. It is **gitignored here and must never be committed** (`.gitignore` excludes `Data/`, `*.zst`, `*.jsonl`, databases/caches). To run anything in these plans:

```bash
# Clone the official data repo alongside this repo (judges: do this)
git clone https://github.com/cloud9esports/stl-hackathon-2026-grid-starter
# Optional: keep only VALORANT, as done locally for this workspace
#   rm -rf stl-hackathon-2026-grid-starter/lol  and filter meta/*.csv to title == "val"

export STL_DATA_DIR=/absolute/path/to/stl-hackathon-2026-grid-starter
```

In this workspace the local (gitignored, never pushed) clone is `./Data`, already cleaned to Valorant-only: `val/` (857 series), `val-ability-supplements/` (856 series), `meta/` filtered to `title=val`.

## Backend (Utility engine implemented — Operator/Scout are UI previews)

Python + FastAPI, local-first: the backend serves the frontend and API from one origin (`localhost:8000`). It reads data only from your linked local clone — nothing is uploaded, and the GRID data is never committed (derived cache lives in gitignored `work/`).

```bash
# Python 3.14 recommended (built-in zstd); older versions work via the zstandard package in requirements
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --port 8000
# open http://localhost:8000 → Choose Data Folder → Utility Engine → Run
```

Implemented endpoints: `POST /api/pick-folder` (native OS folder dialog), `POST /api/validate-data`, `POST /api/utility` (placeable setups: heat grid + clusters + evidence). Operator/Scout endpoints return demo-mode results in the UI until those engines land. Set `STL_DATA_DIR` to your data clone path to skip the folder picker.

## Tooling

Built with JetBrains tools (**PyCharm** primary, **DataGrip** for meta/cache inspection, **Junie / JetBrains Air** for AI-assisted scaffolding) — see each `plan.md` for the per-project tooling story. Python 3.14 recommended (built-in zstd streaming).

## Status

- **Frontend:** complete UI for the home page + all 3 tools (link to `frontend/`; serve via the backend above or any static server).
- **Utility Placement & Ability Analysis Engine:** backend implemented (placeable-only taxonomy, streaming extractor + cache, `/api/utility` with setup clustering) and wired to the frontend.
- **Operator Profiler / Automated Scouting Report:** UI complete, demo-mode results; backends next per their `plan.md` guides.
