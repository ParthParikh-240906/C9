"""Build/verify the placeable-ability taxonomy from the real data.

Joins supplement casts to rosters (player -> agent) over a diverse sample of
series and lists every ability ID actually present per agent. The INCLUDE set
in taxonomy.json is hand-classified by the criterion in the plan:
deployed within placement range of the caster (not thrown / sky-targeted /
self-locating). This script reports which included IDs were observed and
which observed IDs are NOT included, so classification mistakes surface.

Usage:  python -m backend.build_taxonomy [data_dir] [sample_every_n]
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

try:
    from compression import zstd
except ImportError:  # Python < 3.14
    import zstandard as zstd  # type: ignore

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = set(json.loads((Path(__file__).parent / "taxonomy.json").read_text())["include"])


def read_jsonl_zst(path):
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def main():
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "Data"
    every = int(sys.argv[2]) if len(sys.argv) > 2 else 20

    roster_agent = {}
    with open(data_dir / "meta" / "rosters.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("title") == "val":
                roster_agent[(r["game_id"], r["player_id"])] = r["character_name"]

    supp_files = sorted((data_dir / "val-ability-supplements").glob("*.jsonl.zst"))
    sampled = supp_files[::every]
    print(f"scanning {len(sampled)} of {len(supp_files)} supplement files (every {every}th)")

    by_agent = defaultdict(set)
    for p in sampled:
        for c in read_jsonl_zst(p):
            agent = roster_agent.get((c["game_id"], c["player_id"]), "?")
            if c.get("ability"):
                by_agent[agent].add(c["ability"])

    observed = set().union(*by_agent.values()) if by_agent else set()
    print("\n--- abilities observed per agent (sample) ---")
    for agent in sorted(by_agent):
        inc = sorted(a for a in by_agent[agent] if a in INCLUDE)
        exc = sorted(a for a in by_agent[agent] if a not in INCLUDE)
        print(f"{agent}: include={inc}  exclude={exc}")

    print("\n--- taxonomy check ---")
    print("included IDs observed in sample:", sorted(INCLUDE & observed))
    print("included IDs NOT observed in sample:", sorted(INCLUDE - observed))
    print("agents with included abilities:", sorted(a for a, s in by_agent.items() if s & INCLUDE))


if __name__ == "__main__":
    main()
