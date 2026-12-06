#!/usr/bin/env python3
"""trial_stack.py — stack free-trial offers for ANY Play-billing app.

Generalised from the Google One "stack the trials" trick: query a list of
product ids through the app's own BillingClient (frida), keep the offers
whose first pricing phase is free, sort them, and hand the whole set to one
checkout so a single $0 subscription covers all of them.

    trial_stack.py --discover --pkg com.google.android.apps.youtube.music
    trial_stack.py --pkg com.google.android.apps.youtube.music \
        --skus youtube_premium_monthly,... --launch

The lib (_plan_a_lib) lives next to the Google One kit; override with
PLAN_A_LIB if it moves.
"""

import argparse
import os
import sys

os.environ.setdefault("ADB_PATH", r"C:\pro\pro\platform-tools\adb.exe")
_LIB = os.environ.get("PLAN_A_LIB", r"C:\pro\pro\_plan_a_lib")
sys.path.insert(0, _LIB)

import plan_a_device as device          # noqa: E402
import multiline_ultra as M             # noqa: E402

# ids worth trying when you do not know the target's product ids
DISCOVER = [
    "premium", "monthly", "yearly", "trial",
    "youtube_premium", "youtube_premium_monthly", "ytm_premium",
    "music_premium", "premium_monthly", "premium_premium",
    "g1.2tb.ai.18months_eft", "g1.2tb.ai.12months_eft",
    "grokbot.ultra", "grokbot.premium", "grokbot.plus",
]


def period_to_months(period):
    import re
    m = re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?",
                     (period or "").strip())
    if not m:
        return 0.0
    y, mo, w, d = (int(g or 0) for g in m.groups())
    return y * 12 + mo + w * 7 / 30.0 + d / 30.0


def free_trials(offers):
    """Offers whose first pricing phase costs nothing, deduped by product."""
    seen, trials = set(), []
    for row in offers:
        prod, token = row.get("product"), row.get("token")
        phases = row.get("phases")
        if not prod or not token or prod in seen:
            continue
        if not isinstance(phases, list) or not phases:
            continue
        head = phases[0]
        try:
            if int(head.get("micros") or -1) != 0:
                continue
        except (TypeError, ValueError):
            continue
        months = period_to_months(head.get("period"))
        if months <= 0:
            continue
        seen.add(prod)
        trials.append({"product": prod, "offerId": row.get("id") or "(base)",
                       "token": token, "months": months})
    trials.sort(key=lambda t: t["months"])
    return trials


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True, help="app package to hook")
    ap.add_argument("--skus", default="", help="comma-separated product ids")
    ap.add_argument("--serial", default="127.0.0.1:16384")
    ap.add_argument("--discover", action="store_true",
                    help="query DISCOVER list and print every resolved offer")
    ap.add_argument("--launch", action="store_true",
                    help="hand the free trials to one checkout")
    a = ap.parse_args()

    skus = [s.strip() for s in a.skus.split(",") if s.strip()] or DISCOVER

    device.ADB = os.environ["ADB_PATH"]
    device.SERIAL = None
    device.sh("connect", a.serial)
    device.SERIAL = a.serial
    device.PKG = a.pkg
    device.ensure_root()

    with M.FridaBridge() as bridge:
        offers = bridge.query(skus)
        print("\nresolved %d / %d product ids" % (len(offers), len(skus)))
        for row in offers:
            head = (row.get("phases") or [{}])[0]
            print("  %-34s offer=%-14s period=%-6s micros=%s"
                  % (row.get("product"), row.get("id"), head.get("period"),
                     head.get("micros")))

        trials = free_trials(offers)
        print("\nfree trials: %d" % len(trials))
        for t in trials:
            print("  %-34s %-14s %.0f month(s)"
                  % (t["product"], t["offerId"], t["months"]))

        if a.launch and trials:
            items = [{"product": t["product"], "offerToken": t["token"],
                      "keep": False} for t in trials]
            bridge.launch({"action": "launch", "stage": "stack-trials",
                           "oldToken": "", "items": items,
                           "expectedProducts": [t["product"] for t in trials]})
            print("\ncheckout launched with %d stacked trial(s)" % len(items))
        elif a.launch:
            print("\nnothing to stack — no free trial offers")


if __name__ == "__main__":
    main()
