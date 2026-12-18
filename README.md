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

## Tooling

Built with JetBrains tools (**PyCharm** primary, **DataGrip** for meta/cache inspection, **Junie / JetBrains Air** for AI-assisted scaffolding) — see each `plan.md` for the per-project tooling story. Python 3.14 recommended (built-in zstd streaming).

## Status

Planning phase: detailed `plan.md` build guides complete for all three projects. Implementation to follow per-folder.
