"""SQLite cache for extracted placeable casts.

The cache lives in work/ (gitignored) and is derived from licensed data —
it must never be committed. One row per placeable cast, plus per-round
team/side rows for denominators, and extraced-series bookkeeping.
"""
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "work" / "utility_cache.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS casts (
    id INTEGER PRIMARY KEY,
    series_id TEXT, game_id TEXT, round_no INTEGER, t_sec REAL,
    occurred_at TEXT, team_id TEXT, player_id TEXT, player_name TEXT,
    agent TEXT, ability TEXT, map TEXT, patch TEXT, event TEXT,
    scheduled_start TEXT, side TEXT, x REAL, y REAL, z REAL,
    vx REAL, vy REAL, vz REAL, quality TEXT
);
CREATE TABLE IF NOT EXISTS rounds (
    game_id TEXT, series_id TEXT, round_no INTEGER, team_id TEXT, side TEXT,
    map TEXT, patch TEXT, event TEXT, scheduled_start TEXT,
    PRIMARY KEY (game_id, round_no, team_id)
);
CREATE TABLE IF NOT EXISTS maps (
    map TEXT PRIMARY KEY, min_x REAL, min_y REAL, max_x REAL, max_y REAL
);
CREATE TABLE IF NOT EXISTS ingested (
    series_id TEXT PRIMARY KEY, extracted_at TEXT, cast_count INTEGER
);
CREATE INDEX IF NOT EXISTS idx_casts_team_map ON casts(team_id, map, ability);
CREATE INDEX IF NOT EXISTS idx_casts_series ON casts(series_id);
CREATE INDEX IF NOT EXISTS idx_rounds_team ON rounds(team_id, map, side);
"""


class Store:
    def __init__(self, db_path=DB_PATH):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 4:  # schema/semantics changed (added quality) — re-extract lazily
            self.conn.executescript(
                "DROP TABLE IF EXISTS casts; DROP TABLE IF EXISTS rounds;"
                "DROP TABLE IF EXISTS maps; DROP TABLE IF EXISTS ingested;"
            )
            self.conn.execute("PRAGMA user_version = 4")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def is_ingested(self, series_id):
        row = self.conn.execute(
            "SELECT 1 FROM ingested WHERE series_id = ?", (series_id,)
        ).fetchone()
        return row is not None

    def save_series(self, series_id, casts, rounds, maps, extracted_at):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.execute("DELETE FROM casts WHERE series_id = ?", (series_id,))
                cur.execute("DELETE FROM rounds WHERE series_id = ?", (series_id,))
                if casts:
                    cur.executemany(
                        "INSERT INTO casts (series_id, game_id, round_no, t_sec, occurred_at,"
                        " team_id, player_id, player_name, agent, ability, map, patch, event,"
                        " scheduled_start, side, x, y, z, vx, vy, vz, quality)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        casts,
                    )
                if rounds:
                    cur.executemany(
                        "INSERT OR REPLACE INTO rounds VALUES (?,?,?,?,?,?,?,?,?)", rounds
                    )
                for m, b in maps.items():
                    cur.execute(
                        "INSERT OR REPLACE INTO maps VALUES (?,?,?,?,?)",
                        (m, b["min_x"], b["min_y"], b["max_x"], b["max_y"]),
                    )
                cur.execute(
                    "INSERT OR REPLACE INTO ingested VALUES (?,?,?)",
                    (series_id, extracted_at, len(casts)),
                )
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def query(self, sql, params=()):
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def closing(self):
        self.conn.close()
