"""C9 Tactical Scouting backend (local-first).

Run:  uvicorn backend.main:app --port 8000     (from the repo root)
Then open http://localhost:8000 — this server serves the frontend AND the API,
so double-click judges just need Python + the two repos (ours + GRID data).

Endpoints the frontend already calls (see frontend/js/shared.js):
  POST /api/pick-folder    {}                 -> { path }   native OS folder dialog
  POST /api/validate-data { path? }          -> layout + counts for the chosen folder
  POST /api/utility       { ...filters }     -> placeable setup analysis (this step)
  POST /api/operator      { ...filters }     -> Operator/Odin tendency profile
  POST /api/scout         ...                -> 404 until that engine lands (demo fallback)
"""
import csv
import logging
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


class _QuietAccessLog(logging.Filter):
    """Silence routine polls (health checks, favicon probes) in uvicorn access logs."""
    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:
            return True
        # /v1/models polls come from a browser AI extension probing localhost —
        # not this app (no such route); silence them too.
        return not any(p in msg for p in ('"GET /health', '"GET /v1/models', "favicon", "apple-touch-icon"))


logging.getLogger("uvicorn.access").addFilter(_QuietAccessLog())

from . import engine, operator_engine
from .operator_store import OperatorStore
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"

app = FastAPI(title="C9 Tactical Scouting backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # local dev tool; cloud preview talks to localhost too
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
)

store = Store()
op_store = OperatorStore()


@app.get("/api/health")
@app.get("/health")  # alias: some browser tooling polls /health — keep it 200 (and log-filtered)
def health():
    return {"ok": True, "service": "c9-backend"}


@app.get("/favicon.ico")
def favicon():
    png = FRONTEND_DIR / "assets" / "favicon.png"
    if png.is_file():
        return FileResponse(png, media_type="image/png")
    return FileResponse(FRONTEND_DIR / "assets" / "favicon.svg", media_type="image/svg+xml")


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return FileResponse(FRONTEND_DIR / "assets" / "apple-touch-icon.png", media_type="image/png")


def _pick_folder_native():
    """Open the OS folder dialog on the machine running this server (the judge's)."""
    if sys.platform == "darwin":
        script = 'POSIX path of (choose folder with prompt "Select your GRID data folder (contains val/, meta/, val-ability-supplements/)")'
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode != 0:
            return None  # cancelled or error
        p = r.stdout.strip()
        return p or None
    if sys.platform.startswith("win"):
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
            "$d.Description = 'Select your GRID data folder (contains val, meta, val-ability-supplements)';"
            "if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath }"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None
        p = r.stdout.strip()
        return p or None
    # Linux: tkinter first, zenity fallback
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        p = filedialog.askdirectory(title="Select GRID data folder")
        root.destroy()
        return p or None
    except Exception:
        try:
            r = subprocess.run(["zenity", "--file-selection", "--directory",
                                  "--title=Select GRID data folder"],
                                 capture_output=True, text=True)
            p = r.stdout.strip()
            return p or None
        except Exception:
            return None


@app.post("/api/pick-folder")
def pick_folder():
    repo = engine.default_data_dir()
    path = _pick_folder_native()
    if path:
        return {"path": path, "source": "native-dialog"}
    # Dialog unavailable/cancelled: fall back to the default locations if present.
    if repo.is_dir():
        return {"path": str(repo), "source": "default", "note": "native dialog cancelled/unavailable; using default data folder"}
    return {"path": None, "cancelled": True}


@app.post("/api/validate-data")
def validate_data(payload: dict = {}):
    data_dir = engine.resolve_data_dir(payload.get("path") or payload.get("dataPath"))
    layout = {
        "valSeriesCsv": (data_dir / "val" / "series.csv").is_file(),
        "metaGamesCsv": (data_dir / "meta" / "games.csv").is_file(),
        "metaRostersCsv": (data_dir / "meta" / "rosters.csv").is_file(),
        "supplementsDir": (data_dir / "val-ability-supplements").is_dir(),
    }
    errors = [k for k, v in layout.items() if not v]
    out = {"ok": not errors, "path": str(data_dir), "layout": layout, "errors": errors}
    if layout["valSeriesCsv"]:
        try:
            with open(data_dir / "val" / "series.csv", newline="", encoding="utf-8") as f:
                out["seriesCount"] = sum(1 for _ in csv.DictReader(f))
        except Exception as e:  # pragma: no cover
            out["seriesError"] = str(e)
    if layout["supplementsDir"]:
        try:
            out["supplementCount"] = sum(
                1 for _ in (data_dir / "val-ability-supplements").glob("*.jsonl.zst")
            )
        except Exception:
            pass
    if layout["metaGamesCsv"]:
        try:
            idx = engine.load_index(data_dir)
            out["validValGames"] = len(idx["valid_games"])
            out["maps"] = sorted({g["map"] for g in idx["valid_games"].values()})
        except Exception as e:
            out["indexError"] = str(e)
    return out


@app.get("/api/players")
def players(team: str = ""):
    """Player names for a team (from rosters), most series first — feeds the Player filter."""
    data_dir = engine.resolve_data_dir()
    index = engine.load_index(data_dir)
    team_ids = engine.resolve_team_ids(index, team) if team else set()
    if not team_ids:
        return {"players": []}
    seen = {}
    for (gid, pid), r in index["rosters"].items():
        if r.get("team_id") in team_ids and r.get("player_name"):
            e = seen.setdefault(r["player_name"], {"name": r["player_name"], "series": set(), "agents": set()})
            e["series"].add(r["series_id"])
            if r.get("character_name"):
                e["agents"].add(r["character_name"])
    out = [{"name": v["name"], "series": len(v["series"]), "agents": sorted(v["agents"])}
           for v in seen.values()]
    out.sort(key=lambda x: -x["series"])
    return {"team": team, "players": out}


@app.post("/api/utility")
def utility(payload: dict):
    data_path = payload.get("dataPath") or None
    if not data_path and payload.get("dataFolder"):
        data_path = None  # browser-picked folder: backend resolves via default/env
    data_dir = engine.resolve_data_dir(data_path)
    try:
        index = engine.load_index(data_dir)
        result = engine.aggregate_utility(store, index, data_dir, payload)
        result["dataPath"] = str(data_dir)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=f"data folder problem: {e}")


@app.post("/api/operator")
def operator(payload: dict):
    data_path = payload.get("dataPath") or None
    data_dir = engine.resolve_data_dir(data_path)
    try:
        index = engine.load_index(data_dir)
        result = operator_engine.aggregate_operator(op_store, index, data_dir, payload)
        result["dataPath"] = str(data_dir)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=f"data folder problem: {e}")


# Static frontend last (catch-all): same server serves the UI at /
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
