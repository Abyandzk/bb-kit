#!/usr/bin/env python3
"""init-capture.py - scaffold the capture tree for a OneDoc test session.

Desk-prep tool: creates captures/<date>-<label>/ with one subdirectory per
hypothesis, each holding a notes.md skeleton and empty dirs for requests.
Nothing here touches the network.

Usage:
  python3 init-capture.py S2                     # all five Session-2 hyps
  python3 init-capture.py S1 --hyps A1 A2 B3     # subset, Session-1 style
  python3 init-capture.py S2 --root ../captures

Tree per hypothesis:
  <date>-<label>/<H>/
    notes.md          filled on test day (claims -> evidence lines)
    requests/         pace.py / burst.py output lands here
    artifacts/        screenshots, HAR, decoded tokens (REDACT before share)
"""
import argparse
import sys
from datetime import date
from pathlib import Path

SESSIONS = {
    "S1": ["A1", "A2", "B3", "A3", "B2"],
    "S2": ["C1", "D1", "D2", "B1", "C2"],
}

NOTES = """# {h} capture notes ({date}, session {label})

Control first. Own accounts only. Budget: log every SMS/email in ../budget.

## Claim under test
(from HYP-ONEDOC-SESSION2-ENRICHED-2026-11-27.md, section {h})

## Result
- [ ] control 200 as expected: yes/no
- [ ] discriminator/negative control run: yes/no
- [ ] proof standard met (see (d) of the H section): yes/no

## Evidence index
| # | file | what it shows |
|---|------|---------------|
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("label", help="session label, e.g. S2")
    ap.add_argument("--hyps", nargs="*", help="subset of hypotheses")
    ap.add_argument("--root", default=str(Path(__file__).parent / "captures"))
    a = ap.parse_args()

    hyps = a.hyps or SESSIONS.get(a.label)
    if not hyps:
        print(f"unknown session {a.label!r}; known: {', '.join(SESSIONS)} "
              f"(or pass --hyps)")
        return 2

    base = Path(a.root) / f"{date.today().isoformat()}-{a.label}"
    for h in hyps:
        d = base / h
        (d / "requests").mkdir(parents=True, exist_ok=True)
        (d / "artifacts").mkdir(exist_ok=True)
        notes = d / "notes.md"
        if not notes.exists():
            notes.write_text(NOTES.format(h=h, date=date.today().isoformat(),
                                          label=a.label))
        print(f"  {d}/")
    print(f"capture tree ready: {base}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
