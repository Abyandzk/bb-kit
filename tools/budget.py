#!/usr/bin/env python3
"""budget.py - OneDoc notification budget tracker (30 SMS/email total,
soft cap ~10 per session). State lives in budget.json next to this script
(override with BUDGET_FILE env var for smoke tests).

Usage:
  python3 budget.py add --session S2 --type sms --target "+41..." --purpose "D2 guest B booking"
  python3 budget.py list
  python3 budget.py status [--session S2]

Exit codes: 0 = under caps, 2 = per-session cap reached, 3 = total cap reached.
add refuses to record past the total cap unless --force.
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

TOTAL_CAP = 30
SESSION_CAP = 10


def load(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {"total_cap": TOTAL_CAP, "session_cap": SESSION_CAP, "entries": []}


def save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("--session", required=True, help="e.g. S1, S2")
    p_add.add_argument("--type", choices=["sms", "email"], required=True)
    p_add.add_argument("--target", required=True, help="own alias only")
    p_add.add_argument("--purpose", required=True)
    p_add.add_argument("--force", action="store_true")

    sub.add_parser("list")

    p_status = sub.add_parser("status")
    p_status.add_argument("--session")

    a = ap.parse_args()
    path = Path(os.environ.get("BUDGET_FILE",
                               Path(__file__).parent / "budget.json"))
    data = load(path)

    if a.cmd == "add":
        total = len(data["entries"])
        if total >= data["total_cap"] and not a.force:
            print(f"REFUSED: total cap {data['total_cap']} reached "
                  f"({total} logged). Use --force only with BOS approval.")
            return 3
        data["entries"].append({
            "date": date.today().isoformat(),
            "session": a.session,
            "type": a.type,
            "target": a.target,
            "purpose": a.purpose,
        })
        save(path, data)
        in_session = sum(1 for e in data["entries"]
                         if e["session"] == a.session)
        print(f"logged: {a.type} for {a.session} "
              f"(session {in_session}/{data['session_cap']}, "
              f"total {len(data['entries'])}/{data['total_cap']})")
        if len(data["entries"]) >= data["total_cap"]:
            return 3
        if in_session >= data["session_cap"]:
            print(f"WARNING: session cap {data['session_cap']} reached "
                  f"for {a.session}.")
            return 2
        return 0

    if a.cmd == "list":
        for i, e in enumerate(data["entries"], 1):
            print(f"{i:02d} {e['date']} {e['session']} {e['type']:5s} "
                  f"{e['target']} <- {e['purpose']}")
        print(f"-- {len(data['entries'])}/{data['total_cap']} used")
        return 0

    # status
    total = len(data["entries"])
    print(f"total: {total}/{data['total_cap']}")
    for s in sorted({e["session"] for e in data["entries"]}):
        n = sum(1 for e in data["entries"] if e["session"] == s)
        print(f"  {s}: {n}/{data['session_cap']}")
    if a.session:
        n = sum(1 for e in data["entries"] if e["session"] == a.session)
        print(f"{a.session}: {n}/{data['session_cap']} "
              f"({data['session_cap'] - n} left before session cap)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
