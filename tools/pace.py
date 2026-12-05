#!/usr/bin/env python3
"""pace.py - paced single requests / small sequences, default 2 req/s (0.5 s gap).

Desk-prep tool for OneDoc Sessions 1-2. TEST-DAY ONLY: never point at a live
target from the desk. Every request is written to the capture dir:
  request-NN.txt   method, url, headers, body
  response-NN.txt  status, headers, body
Capture naming per kit/README.md. Indices CONTINUE from the highest existing
capture in --out (never overwrites an earlier run).

Usage:
  # single request
  python3 pace.py --method GET --url https://api.example/v0/x \\
      --header "X-Token: uid.token" --out ../captures/C1

  # sequence from a plan file (one "METHOD URL [body_file]" per line),
  # control line first, then the test line
  python3 pace.py --plan plan.txt --out ../captures/C1

Flags:
  --gap 0.5          seconds between requests (2 req/s default; never lower
                     than program rules allow)
  --data '{"k":1}'   inline body (single-request mode)
  --ignore-status    do not exit(1) on non-2xx (default: log only, exit 0)
"""
import argparse
import json
import sys
import time
from pathlib import Path

import httpx

REQ_BUDGET_QUIET = 0  # set 1 to silence the per-request printed status


def next_index(out: Path) -> int:
    """Continue from the highest existing capture index (never overwrite)."""
    highest = 0
    for f in out.glob("request-*.txt"):
        try:
            highest = max(highest, int(f.stem.split("-")[1]))
        except (IndexError, ValueError):
            continue
    return highest + 1


def log_line(out: Path, idx: int, label: str, text: str) -> None:
    (out / f"{label}-{idx:02d}.txt").write_text(text, encoding="utf-8")


def fire(client: httpx.Client, method: str, url: str, headers: dict,
         body: str | None, out: Path, idx: int) -> int:
    req = client.build_request(method, url, headers=headers,
                               content=body.encode() if body else None)
    resp = client.send(req)
    req_dump = f"{method} {url}\n\n" + "\n".join(
        f"{k}: {v}" for k, v in sorted(req.headers.items()))
    if body:
        req_dump += f"\n\n{body}"
    resp_dump = f"{resp.status_code}\n\n" + "\n".join(
        f"{k}: {v}" for k, v in sorted(resp.headers.items())) + f"\n\n{resp.text}"
    log_line(out, idx, "request", req_dump)
    log_line(out, idx, "response", resp_dump)
    if not REQ_BUDGET_QUIET:
        print(f"[{idx:02d}] {method} {url} -> {resp.status_code} "
              f"({len(resp.content)} bytes)")
    return resp.status_code


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan")
    ap.add_argument("--method", default="GET")
    ap.add_argument("--url")
    ap.add_argument("--header", action="append", default=[],
                    help="repeatable, 'Name: value'")
    ap.add_argument("--data")
    ap.add_argument("--out", required=True)
    ap.add_argument("--gap", type=float, default=0.5)
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    headers = {}
    for h in a.header:
        name, _, value = h.partition(":")
        headers[name.strip()] = value.strip()

    jobs = []
    if a.plan:
        for line in Path(a.plan).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            jobs.append((parts[0], parts[1],
                         Path(parts[2]).read_text() if len(parts) > 2 else None))
    elif a.url:
        jobs = [(a.method.upper(), a.url, a.data)]
    else:
        ap.error("need --plan or --url")

    with httpx.Client(timeout=15.0, follow_redirects=False) as client:
        last = 0.0
        for i, (method, url, body) in enumerate(jobs, next_index(out)):
            wait = a.gap - (time.monotonic() - last)
            if wait > 0 and i > 1:
                time.sleep(wait)
            status = fire(client, method, url, headers, body, out, i)
            last = time.monotonic()
            if status >= 400:
                print(f"    note: non-2xx ({status}) captured, see "
                      f"response-{i:02d}.txt")
    print(f"done: {len(jobs)} request(s) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
