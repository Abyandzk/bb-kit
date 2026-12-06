#!/usr/bin/env python3
"""id_capture.py — learn an app's Play product ids by watching what it asks for.

Guessing product ids works only when they leak into the APK. Usually they do
not. The app already knows them: it calls BillingClient.queryProductDetailsAsync
with the ids it wants. Hook that call, open the upgrade screen by hand, and the
ids scroll past.

    id_capture.py --pkg com.google.android.apps.youtube.music --seconds 45
    (then open the app's Premium / upgrade screen while it listens)
"""

import argparse
import os
import sys
import time

os.environ.setdefault("ADB_PATH", r"C:\pro\pro\platform-tools\adb.exe")
sys.path.insert(0, os.environ.get("PLAN_A_LIB", r"C:\pro\pro\_plan_a_lib"))

import frida                            # noqa: E402
import plan_a_device as device          # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

JS = r'''
function hookOnce() {
  var names = [
    "com.android.billingclient.api.BillingClientImpl",
    "com.android.billingclient.api.BillingClient"
  ];
  var hooked = 0;
  for (var n = 0; n < names.length; n++) {
    var K;
    try { K = Java.use(names[n]); } catch (e) { continue; }
    try {
      var ov = K.queryProductDetailsAsync.overloads;
      for (var i = 0; i < ov.length; i++) {
        (function (m) {
          m.implementation = function (params, listener) {
            var out = [];
            try {
              var list = params.getProductList();
              var Product = Java.use("com.android.billingclient.api.QueryProductDetailsParams$Product");
              for (var j = 0; j < list.size(); j++) {
                out.push(String(Java.cast(list.get(j), Product).getProductId()));
              }
            } catch (e) { out.push("ERR:" + e); }
            send({ev: "query", products: out});
            return m.call(this, params, listener);
          };
        })(ov[i]);
        hooked++;
      }
    } catch (e) {}
  }
  return hooked;
}

var tries = 0;
var timer = setInterval(function () {
  tries++;
  var n = 0;
  try { n = hookOnce(); } catch (e) { send({ev: "err", msg: String(e)}); }
  if (n > 0) {
    send({ev: "hooked", count: n});
    clearInterval(timer);
  } else if (tries > 40) {
    send({ev: "gaveup"});
    clearInterval(timer);
  }
}, 500);
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True)
    ap.add_argument("--serial", default="127.0.0.1:16384")
    ap.add_argument("--seconds", type=int, default=45)
    a = ap.parse_args()

    device.ADB = os.environ["ADB_PATH"]
    device.SERIAL = None
    device.sh("connect", a.serial)
    device.SERIAL = a.serial
    device.PKG = a.pkg
    device.ensure_root()
    device.ensure_frida_server(27042)
    device.sh("forward", "tcp:27042", "tcp:27042")

    pid = device.launch_app()
    if not pid:
        sys.exit("could not launch %s" % a.pkg)
    time.sleep(1)

    dev = frida.get_device_manager().add_remote_device("127.0.0.1:27042")
    session = dev.attach(pid)
    script = session.create_script(JS)

    seen = []

    def on_message(msg, _data):
        if msg.get("type") == "error":
            print("  JS error: %s" % str(msg.get("stack") or msg.get("description"))[:300],
                  flush=True)
            return
        payload = msg.get("payload") or {}
        ev = payload.get("ev")
        if ev == "query":
            for p in payload.get("products") or []:
                if p not in seen:
                    seen.append(p)
                    print("  ID: %s" % p, flush=True)
        elif ev == "err":
            print("  hook retry: %s" % payload.get("msg"), flush=True)
        elif ev == "gaveup":
            print("  gave up: BillingClient never appeared", flush=True)
        elif ev == "hooked":
            print("  hooked BillingClient — open the upgrade screen now", flush=True)

    script.on("message", on_message)
    script.load()
    print("listening %ds on %s ..." % (a.seconds, a.pkg), flush=True)
    time.sleep(a.seconds)
    session.detach()
    print("\ncaptured %d product id(s)" % len(seen))
    for p in seen:
        print("  %s" % p)


if __name__ == "__main__":
    main()
