#!/usr/bin/env python3
"""trial_stack.py — scan and stack Play-billing offers for ANY app.

Three things this can pull, from the same BillingClient the app uses:

  free trial   first pricing phase costs 0        -> stack many, one $0 checkout
  intro price  a named offer cheaper than base    -> 75-90% off for N months
  base plan    the normal monthly price           -> reference point

    trial_stack.py --pkg <pkg> --discover
    trial_stack.py --pkg <pkg> --skus a,b,c --oem 10
    trial_stack.py --pkg <pkg> --skus a,b --intro --launch
    trial_stack.py --pkg <pkg> --discover --json

--oem N expands every sku with .1 .. .N, because those suffixes are separate
trial counters on Google's side (20 independent 12-month pools in the wild).
"""

import argparse
import json
import os
import re
import sys

os.environ.setdefault("ADB_PATH", r"C:\pro\pro\platform-tools\adb.exe")
_LIB = os.environ.get("PLAN_A_LIB", r"C:\pro\pro\_plan_a_lib")
sys.path.insert(0, _LIB)

import plan_a_device as device          # noqa: E402
import multiline_ultra as M             # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

DISCOVER = [
    "premium", "monthly", "yearly", "trial",
    "youtube_premium", "youtube_premium_monthly", "ytm_premium",
    "music_premium", "premium_monthly",
    "g1.2tb.ai.12months_eft", "g1.2tb.ai.subs_variant",
    "g1.ai.pro", "g1.20tb.v2", "g1.play.20tb",
]


def period_to_months(period):
    m = re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?",
                     (period or "").strip())
    if not m:
        return 0.0
    y, mo, w, d = (int(g or 0) for g in m.groups())
    return y * 12 + mo + w * 7 / 30.0 + d / 30.0


def classify(offers):
    """Split offers into free trials, intro prices and base plans."""
    base = {}
    for row in offers:
        if row.get("id") in (None, "", "null"):
            head = (row.get("phases") or [{}])[0]
            try:
                base[row.get("product")] = int(head.get("micros") or 0)
            except (TypeError, ValueError):
                pass

    free, intro = [], []
    for row in offers:
        prod, token = row.get("product"), row.get("token")
        phases = row.get("phases")
        if not prod or not token or not isinstance(phases, list) or not phases:
            continue
        head = phases[0]
        try:
            micros = int(head.get("micros") or -1)
        except (TypeError, ValueError):
            continue
        months = period_to_months(head.get("period"))
        if months <= 0:
            continue
        rec = {"product": prod, "offerId": row.get("id") or "(base)",
               "token": token, "months": months, "micros": micros,
               "period": head.get("period")}
        if micros == 0:
            free.append(rec)
        elif row.get("id") not in (None, "", "null"):
            b = base.get(prod)
            rec["base_micros"] = b
            rec["off_pct"] = round((1 - micros / b) * 100) if b else None
            intro.append(rec)

    free.sort(key=lambda r: r["months"])
    intro.sort(key=lambda r: (-(r.get("off_pct") or 0), r["months"]))
    return free, intro, base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True)
    ap.add_argument("--skus", default="")
    ap.add_argument("--serial", default="127.0.0.1:16384")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--oem", type=int, default=0,
                    help="also try each sku with .1 .. .N")
    ap.add_argument("--intro", action="store_true",
                    help="with --launch, stack intro prices when no free trial")
    ap.add_argument("--launch", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    skus = [s.strip() for s in a.skus.split(",") if s.strip()] or (
        DISCOVER if a.discover else [])
    if not skus:
        sys.exit("give --skus or --discover")
    if a.oem:
        skus = skus + ["%s.%d" % (s, i) for s in skus for i in range(1, a.oem + 1)]

    device.ADB = os.environ["ADB_PATH"]
    device.SERIAL = None
    device.sh("connect", a.serial)
    device.SERIAL = a.serial
    device.PKG = a.pkg
    device.ensure_root()

    with M.FridaBridge() as bridge:
        offers = bridge.query(skus)

    free, intro, base = classify(offers)

    if a.json:
        print(json.dumps({"free": free, "intro": intro, "base": base},
                         indent=2, ensure_ascii=False))
    else:
        print("\nresolved %d product(s) from %d id(s)" % (len(offers), len(skus)))
        print("\nFREE TRIALS: %d" % len(free))
        for t in free:
            print("  %-36s %-16s %4.0f mo  %s"
                  % (t["product"], t["offerId"], t["months"], t["period"]))
        print("\nINTRO PRICES: %d" % len(intro))
        for t in intro:
            print("  %-36s %-16s %4.0f mo  %s  -%s%%"
                  % (t["product"], t["offerId"], t["months"],
                     t["micros"], t.get("off_pct")))

    if not a.launch:
        return
    picks = free or (intro if a.intro else [])
    if not picks:
        print("\nnothing to stack")
        return
    items = [{"product": t["product"], "offerToken": t["token"], "keep": False}
             for t in picks]
    with M.FridaBridge() as bridge:
        bridge.launch({"action": "launch", "stage": "stack-trials",
                       "oldToken": "", "items": items,
                       "expectedProducts": [t["product"] for t in picks]})
    print("\ncheckout launched with %d item(s)" % len(items))


if __name__ == "__main__":
    main()
