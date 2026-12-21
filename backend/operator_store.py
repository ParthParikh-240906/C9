"""SQLite cache for extracted Operator/Odin possession + position samples.

Lives in work/ (gitignored) alongside the Utility cache — derived from
licensed GRID data, must never be committed. Separate DB file from the
Utility cache so the two extractors never clobber each other's tables.
"""
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "work" / "operator_cache.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS holder_rounds (
    series_id TEXT, game_id TEXT, round_no INTEGER, team_id TEXT, side TEXT,
    map TEXT, patch TEXT, event TEXT, scheduled_start TEXT,
    player_id TEXT, player_name TEXT, agent TEXT, weapon TEXT,
    money INTEGER, loadout_value INTEGER, net_worth INTEGER,
    team_loadout INTEGER, team_money INTEGER,
    weapon_kills INTEGER, died INTEGER, alive_end INTEGER,
    round_won INTEGER, round_duration_sec REAL, cost_ok INTEGER,
    PRIMARY KEY(series_id, game_id, round_no, team_id, player_id, weapon)
);
CREATE TABLE IF NOT EXISTS team_rounds (
    series_id TEXT, game_id TEXT, round_no INTEGER, team_id TEXT, side TEXT,
    map TEXT, patch TEXT, event TEXT, scheduled_start TEXT,
    team_loadout INTEGER, team_money INTEGER, won INTEGER,
    PRIMARY KEY(game_id, round_no, team_id)
);
CREATE TABLE IF NOT EXISTS pos_samples (
    series_id TEXT, game_id TEXT, round_no INTEGER, t_sec REAL, occurred_at TEXT,
    team_id TEXT, player_id TEXT, player_name TEXT, agent TEXT,
    x REAL, y REAL, source TEXT, vx REAL, vy REAL, vz REAL,
    PRIMARY KEY(game_id, player_id, occurred_at, x, y)
);
CREATE TABLE IF NOT EXISTS weapon_kill_rounds (
    series_id TEXT, game_id TEXT, round_no INTEGER, team_id TEXT,
    player_id TEXT, weapon TEXT, kills INTEGER,
    PRIMARY KEY(game_id, round_no, player_id, weapon)
);
CREATE TABLE IF NOT EXISTS maps (
    map TEXT PRIMARY KEY, min_x REAL, min_y REAL, max_x REAL, max_y REAL
);
CREATE TABLE IF NOT EXISTS ingested_op (
    series_id TEXT PRIMARY KEY, extracted_at TEXT, holder_round_count INTEGER
);
CREATE INDEX IF NOT EXISTS idx_op_holder_team ON holder_rounds(team_id, map, weapon);
CREATE INDEX IF NOT EXISTS idx_op_holder_series ON holder_rounds(series_id);
CREATE INDEX IF NOT EXISTS idx_op_teamrounds ON team_rounds(team_id, map, side);
CREATE INDEX IF NOT EXISTS idx_op_pos_game ON pos_samples(game_id, round_no, player_id);
CREATE INDEX IF NOT EXISTS idx_op_pos_series ON pos_samples(series_id);
CREATE INDEX IF NOT EXISTS idx_op_wk_series ON weapon_kill_rounds(series_id);
"""

HOLDER_COLS = (
    "series_id, game_id, round_no, team_id, side, map, patch, event, scheduled_start,"
    " player_id, player_name, agent, weapon, money, loadout_value, net_worth,"
    " team_loadout, team_money, weapon_kills, died, alive_end, round_won,"
    " round_duration_sec, cost_ok"
)


class OperatorStore:
    def __init__(self, db_path=DB_PATH):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:  # v2: aim vectors on samples + weapon_kill_rounds
            self.conn.executescript(
                "DROP TABLE IF EXISTS holder_rounds; DROP TABLE IF EXISTS team_rounds;"
                "DROP TABLE IF EXISTS pos_samples; DROP TABLE IF EXISTS weapon_kill_rounds;"
                "DROP TABLE IF EXISTS maps; DROP TABLE IF EXISTS ingested_op;"
            )
            self.conn.execute("PRAGMA user_version = 2")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def is_ingested(self, series_id):
        row = self.conn.execute(
            "SELECT 1 FROM ingested_op WHERE series_id = ?", (series_id,)
        ).fetchone()
        return row is not None

    def save_series(self, series_id, holder_rounds, team_rounds, pos_samples, maps, extracted_at, kill_rounds=()):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.execute("DELETE FROM holder_rounds WHERE series_id = ?", (series_id,))
                cur.execute("DELETE FROM team_rounds WHERE series_id = ?", (series_id,))
                cur.execute("DELETE FROM pos_samples WHERE series_id = ?", (series_id,))
                cur.execute("DELETE FROM weapon_kill_rounds WHERE series_id = ?", (series_id,))
                if holder_rounds:
                    cur.executemany(
                        f"INSERT OR REPLACE INTO holder_rounds ({HOLDER_COLS})"
                        f" VALUES ({','.join('?' * 24)})",
                        holder_rounds,
                    )
                if team_rounds:
                    cur.executemany(
                        "INSERT OR REPLACE INTO team_rounds VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        team_rounds,
                    )
                if pos_samples:
                    cur.executemany(
                        "INSERT OR IGNORE INTO pos_samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        pos_samples,
                    )
                if kill_rounds:
                    cur.executemany(
                        "INSERT OR REPLACE INTO weapon_kill_rounds VALUES (?,?,?,?,?,?,?)",
                        kill_rounds,
                    )
                for m, b in maps.items():
                    cur.execute(
                        "INSERT OR REPLACE INTO maps VALUES (?,?,?,?,?)",
                        (m, b["min_x"], b["min_y"], b["max_x"], b["max_y"]),
                    )
                cur.execute(
                    "INSERT OR REPLACE INTO ingested_op VALUES (?,?,?)",
                    (series_id, extracted_at, len(holder_rounds)),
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
