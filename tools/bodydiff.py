#!/usr/bin/env python3
"""bodydiff.py - field-level JSON diff for the body-diff discipline
(hunt-session: a bare 200 proves nothing; diff the full body, field by field).

Compares two captured response files (or raw JSON strings), reports paths
that were added / removed / changed, and can ignore volatile fields
(timestamps, ids known to rotate).

Usage:
  python3 bodydiff.py response-01.txt response-02.txt \\
      --ignore createdAt --ignore updatedAt
  python3 bodydiff.py --json '{"a":1}' --json '{"a":2}'

A response file is either raw JSON or "STATUS\\n\\n<headers>\\n\\n<body>"
(pace.py / burst.py capture format) - the body is taken after the last
blank line. Exit 0 = identical (after ignores), 1 = differences, 2 = error.
"""
import argparse
import json
import sys


def split_body(text: str) -> str:
    parts = text.split("\n\n")
    return parts[-1] if len(parts) > 1 else text


def load(path: str | None, raw: str | None) -> dict:
    if raw is not None:
        return json.loads(raw)
    return json.loads(split_body(open(path, encoding="utf-8").read()))


def diff(a, b, path="$", out=None):
    out = out if out is not None else []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"ADDED   {path}.{k} = {b[k]!r}")
            elif k not in b:
                out.append(f"REMOVED {path}.{k} (was {a[k]!r})")
            else:
                diff(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"CHANGED {path}: list length {len(a)} -> {len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out)
    elif a != b:
        out.append(f"CHANGED {path}: {a!r} -> {b!r}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file_a", nargs="?")
    ap.add_argument("file_b", nargs="?")
    ap.add_argument("--json", action="append", default=[],
                    help="raw JSON, repeatable (overrides files)")
    ap.add_argument("--ignore", action="append", default=[],
                    help="top-level field name to ignore, repeatable")
    a = ap.parse_args()

    try:
        if a.json:
            A, B = load(None, a.json[0]), load(None, a.json[1])
        else:
            A, B = load(a.file_a, None), load(a.file_b, None)
    except Exception as e:  # noqa: BLE001
        print(f"error: {e}")
        return 2

    for field in a.ignore:
        A.pop(field, None)
        B.pop(field, None)

    diffs = diff(A, B)
    if not diffs:
        print("IDENTICAL (after ignores)")
        return 0
    print(f"{len(diffs)} difference(s):")
    for d in diffs:
        print(f"  {d}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
