#!/usr/bin/env python3
"""Lead board — PackBoard-style shared lead log for HYP rounds (BOS 2026-12-05).

Ported from T3MP3ST src/pack/board.ts, solo-hunting scale:
  - APPEND-ONLY JSONL log is the source of truth; projections fold on read.
  - DEDUP: a duplicate post collapses into an ENDORSEMENT (+smoke), never a
    second lead card. dedupKey formula (adapted, no line-bucket for web):
      with line:   {path}::{CWE}::{CLASS}::{line // 15}
      path only:   {path}::{CWE}::{CLASS}
    (T3MP3ST buckets white-box lines in 15s; web leads carry endpoint + class.)
  - CLAIM is a real compare-and-set: the script reads the whole log, checks,
    then writes — single-threaded, so no await gap, same HT-1 invariant.
  - REFUTE only APPENDS a vote; status flips to `refuted` at quorum
    (default 2 refuting agents), never unilaterally — HT-2.
  - REPORT is BOUNDED: top-N unclaimed open leads by smoke, char-capped
    (default 4000), same discipline as situationReport().

Usage:
    lead-board.py <board.jsonl> post    --where /servlet/fileservlet --class idor \
                                      [--cwe CWE-639] [--line 123] --title "..." \
                                      [--provenance tool|model] [--agent NAME]
    lead-board.py <board.jsonl> claim   --id L-0001 --agent NAME
    lead-board.py <board.jsonl> release --id L-0001
    lead-board.py <board.jsonl> refute  --id L-0001 --agent NAME [--quorum 2]
    lead-board.py <board.jsonl> report  [--max 8] [--cap 4000]

Exit code: 0 ok, 1 refused (claim denied / not found), 2 usage.
"""
import argparse
import json
import os
import sys
import time

QUORUM_DEFAULT = 2


def now():
    return int(time.time() * 1000)


def dedup_key(where, cwe, cls, line):
    """T3MP3ST dedupKey, adapted: path::CWE::CLASS (::line//15 when a line exists)."""
    c = f"{(cwe or '').upper()}::{(cls or '').lower()}"
    w = (where or "").lower()
    if line is not None:
        return f"{w}::{c}::{line // 15}"
    return f"{w}::{c}"


def load_events(board_path):
    """Read the append-only log. Missing file = empty board (never an error)."""
    events = []
    if os.path.exists(board_path):
        with open(board_path, "r", errors="replace") as fh:
            for lineno, raw in enumerate(fh, 1):
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    events.append(json.loads(raw))
                except json.JSONDecodeError as e:
                    print(f"WARN: {board_path}:{lineno}: bad JSON ({e}) — skipped", file=sys.stderr)
    return events


def append_event(board_path, event):
    """The ONLY writer. Append one JSON line; log is never rewritten."""
    with open(board_path, "a") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def fold(events):
    """Fold the log into current state: leads dict + counters. Same discipline
    as PackBoard (append-only log, folded projections)."""
    leads = {}
    next_id = 1
    for ev in events:
        t = ev.get("type")
        if t == "post":
            leads[ev["id"]] = {
                "id": ev["id"],
                "where": ev.get("where", ""),
                "cwe": ev.get("cwe", ""),
                "class": ev.get("class", ""),
                "line": ev.get("line"),
                "title": ev.get("title", ""),
                "provenance": ev.get("provenance", "model"),
                "dedup_key": ev.get("dedup_key", ""),
                "status": "open",
                "holder": None,
                "smoke": 1,          # the post itself is the first signal
                "endorsers": [ev.get("agent", "?")],
                "refutations": [],
                "posted_at": ev.get("at"),
            }
            next_id = max(next_id, int(ev["id"].split("-")[1]) + 1)
        elif t == "endorse":
            lead = leads.get(ev["id"])
            if lead:
                lead["smoke"] += 1
                lead["endorsers"].append(ev.get("agent", "?"))
        elif t == "claim":
            lead = leads.get(ev["id"])
            if lead:
                lead["status"] = "claimed"
                lead["holder"] = ev.get("agent", "?")
        elif t == "release":
            lead = leads.get(ev["id"])
            if lead and lead["status"] == "claimed":
                lead["status"] = "open"
                lead["holder"] = None
        elif t == "refute":
            lead = leads.get(ev["id"])
            if lead:
                lead["refutations"].append(ev.get("agent", "?"))
        elif t == "status":
            lead = leads.get(ev["id"])
            if lead:
                lead["status"] = ev.get("to", lead["status"])
    return leads, next_id


def next_lead_id(next_id):
    return f"L-{next_id:04d}"


def cmd_post(args):
    events = load_events(args.board)
    leads, next_id = fold(events)
    key = dedup_key(args.where, args.cwe, args.cls, args.line)

    # HT-1 dedup: same key = SAME lead → endorse, never a second card.
    for lead in leads.values():
        if lead["dedup_key"] == key:
            append_event(args.board, {"type": "endorse", "id": lead["id"], "agent": args.agent, "at": now()})
            print(f"ENDORSED {lead['id']} (duplicate of existing lead, smoke -> {lead['smoke'] + 1})")
            return 0

    lid = next_lead_id(next_id)
    append_event(args.board, {
        "type": "post", "id": lid, "at": now(),
        "where": args.where, "cwe": args.cwe or "", "class": args.cls,
        "line": args.line, "title": args.title,
        "provenance": args.provenance, "dedup_key": key, "agent": args.agent,
    })
    print(f"POSTED {lid}  key={key}  provenance={args.provenance}")
    return 0


def _find_lead(leads, lid):
    return leads.get(lid)


def cmd_claim(args):
    """HT-1: real compare-and-set — read whole log, check, write. No gap."""
    leads, _ = fold(load_events(args.board))
    lead = _find_lead(leads, args.id)
    if not lead:
        print(f"REFUSED: no lead {args.id}")
        return 1
    if lead["status"] != "open":
        print(f"REFUSED: {args.id} is {lead['status']}" + (f" by {lead['holder']}" if lead["holder"] else ""))
        return 1
    append_event(args.board, {"type": "claim", "id": args.id, "agent": args.agent, "at": now()})
    print(f"CLAIMED {args.id} by {args.agent}")
    return 0


def cmd_release(args):
    leads, _ = fold(load_events(args.board))
    lead = _find_lead(leads, args.id)
    if not lead:
        print(f"REFUSED: no lead {args.id}")
        return 1
    if lead["status"] != "claimed":
        print(f"REFUSED: {args.id} is not claimed (status {lead['status']})")
        return 1
    append_event(args.board, {"type": "release", "id": args.id, "at": now()})
    print(f"RELEASED {args.id}")
    return 0


def cmd_refute(args):
    """HT-2: refute only APPENDS a vote. The quorum flips the status."""
    leads, _ = fold(load_events(args.board))
    lead = _find_lead(leads, args.id)
    if not lead:
        print(f"REFUSED: no lead {args.id}")
        return 1
    append_event(args.board, {"type": "refute", "id": args.id, "agent": args.agent, "at": now()})
    votes = lead["refutations"] + [args.agent]
    if len(set(votes)) >= args.quorum and lead["status"] == "open":
        append_event(args.board, {"type": "status", "id": args.id, "from": "open", "to": "refuted", "at": now()})
        print(f"REFUTED {args.id} (quorum {args.quorum} reached: {sorted(set(votes))})")
    else:
        print(f"REFUTATION VOTE recorded on {args.id} ({len(set(votes))}/{args.quorum} — status stays {lead['status']})")
    return 0


def cmd_report(args):
    """Bounded situation report: hottest UNCLAIMED open leads first, char-capped."""
    leads, _ = fold(load_events(args.board))
    all_leads = sorted(leads.values(), key=lambda l: (l["posted_at"] or 0))
    open_leads = [l for l in all_leads if l["status"] == "open"]
    unclaimed = [l for l in open_leads if not l["holder"]]
    unclaimed.sort(key=lambda l: (-l["smoke"], l["id"]))

    counts = {"open": 0, "claimed": 0, "refuted": 0}
    for l in all_leads:
        counts[l["status"]] = counts.get(l["status"], 0) + 1

    lines = [f"LEAD BOARD — {len(all_leads)} lead(s): "
             f"{counts.get('open', 0)} open, {counts.get('claimed', 0)} claimed, "
             f"{counts.get('refuted', 0)} refuted"]
    if not unclaimed:
        lines.append("(no unclaimed open leads — claim your work or post new leads)")
    else:
        lines.append(f"Top {min(args.max, len(unclaimed))} unclaimed, by smoke (build on verified leads, "
                     f"do not duplicate claimed work):")
        for l in unclaimed[:args.max]:
            prov = "TOOL" if l["provenance"] == "tool" else "model"
            loc = l["where"] or "(no location)"
            cwe = f" {l['cwe']}" if l["cwe"] else ""
            lines.append(f"  {l['id']} [smoke {l['smoke']}] {l['class']}{cwe} @ {loc} ({prov})")
            lines.append(f"      {l['title']}")
            if l["endorsers"]:
                lines.append(f"      endorsed by: {', '.join(l['endorsers'])}")

    out = "\n".join(lines)
    if len(out) > args.cap:  # hard bound, same invariant as reportCharCap
        out = out[:args.cap] + f"\n… (truncated at {args.cap} chars)"
    print(out)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("board", help="path to the board JSONL (append-only log)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("post", help="post a lead (duplicate key -> endorse)")
    p.add_argument("--where", required=True, help="endpoint/path or surface (e.g. /servlet/fileservlet)")
    p.add_argument("--class", dest="cls", required=True, help="vuln class (e.g. idor, xss, ssti)")
    p.add_argument("--cwe", default="", help="CWE id (e.g. CWE-639)")
    p.add_argument("--line", type=int, default=None, help="source line, if white-box (bucketed in 15s)")
    p.add_argument("--title", required=True)
    p.add_argument("--provenance", choices=["tool", "model"], default="model",
                   help="tool = backed by real tool output; model = asserted (gate caps it)")
    p.add_argument("--agent", default="?")
    p.set_defaults(fn=cmd_post)

    for name, fn, agent in (("claim", cmd_claim, True), ("release", cmd_release, False), ("refute", cmd_refute, True)):
        p = sub.add_parser(name)
        p.add_argument("--id", required=True)
        if agent:
            p.add_argument("--agent", default="?")
        if name == "refute":
            p.add_argument("--quorum", type=int, default=QUORUM_DEFAULT)
        p.set_defaults(fn=fn)

    p = sub.add_parser("report", help="bounded situation report")
    p.add_argument("--max", type=int, default=8)
    p.add_argument("--cap", type=int, default=4000)
    p.set_defaults(fn=cmd_report)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())