#!/usr/bin/env python3
"""id_capture.py — learn an app's Play product ids by watching JSON/Bundle puts.

Product ids usually live on the server and never appear in the APK, and the
billing classes are obfuscated, so hooking BillingClient fails on most apps.
The framework classes are not obfuscated: apps hand the ids to the Play call
as `productId` / `skuId` / `product_id` entries in a JSONObject or a Bundle.
Hook those putters instead, open the upgrade screen by hand, read the log.

    id_capture.py --pkg com.spotify.music --seconds 60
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

SERVER = "/data/local/tmp/frida-server-16.5.9"

JS = r"""
var KEYS = /product_?id|sku_?id|productid|skuid|offer_?id|base_?plan_?id/i;
var IDVAL = /^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+){0,4}$/;

function note(payload) { send(payload); }

function hookJson() {
  var J = Java.use("org.json.JSONObject");
  var ov = J.put.overloads;
  for (var i = 0; i < ov.length; i++) {
    (function (m) {
      m.implementation = function () {
        try {
          var k = String(arguments[0]);
          var v = String(arguments[1]);
          if (KEYS.test(k) || (IDVAL.test(v) && v.length > 5 && v.length < 60)) {
            note({ev: "id", src: "JSONObject", key: k, val: v});
          }
        } catch (e) {}
        return m.apply(this, arguments);
      };
    })(ov[i]);
  }
  return ov.length;
}

function hookBundle() {
  var n = 0;
  var B = Java.use("android.os.Bundle");
  var names = ["putString", "putStringArrayList", "putCharSequence",
               "putParcelableArrayList"];
  for (var i = 0; i < names.length; i++) {
    try {
      var ov = B[names[i]].overloads;
      for (var j = 0; j < ov.length; j++) {
        (function (m) {
          m.implementation = function () {
            try {
              var k = String(arguments[0]);
              var v = String(arguments[1]);
              if (KEYS.test(k)) note({ev: "id", src: "Bundle", key: k, val: v});
            } catch (e) {}
            return m.apply(this, arguments);
          };
        })(ov[j]);
        n++;
      }
    } catch (e) {}
  }
  return n;
}

Java.perform(function () {
  var a = 0, b = 0;
  try { a = hookJson(); } catch (e) {}
  try { b = hookBundle(); } catch (e) {}
  send({ev: "hooked", json: a, bundle: b});
});
"""


def running():
    return (device.sh("shell", "pidof frida-server-16.5.9").strip()
            or device.sh("shell", "pidof frida-server").strip())


def start_server():
    device.sh("connect", os.environ.get("ADB_SERIAL", "127.0.0.1:16384"))
    device.sh("forward", "tcp:27042", "tcp:27042")
    if running():
        return "running:" + running()
    device.sh("shell", "setsid %s -l 0.0.0.0:27042 >/dev/null 2>&1 < /dev/null &" % SERVER)
    for _ in range(12):
        time.sleep(0.4)
        if running():
            break
    return "started:" + running()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True)
    ap.add_argument("--serial", default="127.0.0.1:16384")
    ap.add_argument("--seconds", type=int, default=60)
    a = ap.parse_args()

    device.ADB = os.environ["ADB_PATH"]
    device.SERIAL = None
    device.sh("connect", a.serial)
    device.SERIAL = a.serial
    device.PKG = a.pkg
    device.ensure_root()

    def attach_retry(tries=4):
        last = None
        for i in range(tries):
            try:
                device.sh("connect", a.serial)
                device.sh("forward", "tcp:27042", "tcp:27042")
                time.sleep(0.4)
                dev = frida.get_device_manager().add_remote_device("127.0.0.1:27042")
                dev.enumerate_processes()
                pid = device.sh("shell", "pidof %s" % a.pkg).strip()
                if not pid:
                    pid = device.launch_app()
                time.sleep(0.6)
                # frida 16.5.9 cannot resolve a numeric pid string, only names
                procs = [x for x in dev.enumerate_processes() if x.pid == int(pid)]
                target = procs[0].name if procs else a.pkg
                return dev, dev.attach(target)
            except Exception as e:
                last = e
                print("  attach attempt %d failed: %s" % (i + 1, str(e)[:80]),
                      flush=True)
                try:
                    device.sh("connect", a.serial)
                    start_server()
                except Exception:
                    pass
        raise SystemExit("attach failed: %s" % last)

    print("  frida-server: %s" % start_server(), flush=True)
    dev, session = attach_retry()
    script = session.create_script(JS)

    seen = []

    def on_message(msg, _data):
        if msg.get("type") == "error":
            print("  JS error: %s" % str(msg.get("stack") or msg.get("description"))[:300],
                  flush=True)
            return
        payload = msg.get("payload") or {}
        ev = payload.get("ev")
        if ev == "hooked":
            print("  hooked JSONObject=%s Bundle=%s — open the upgrade screen"
                  % (payload.get("json"), payload.get("bundle")), flush=True)
        elif ev == "id":
            v = payload.get("val", "")
            key = payload.get("key", "")
            line = "%s %s = %s" % (payload.get("src"), key, v)
            if line not in seen:
                seen.append(line)
                print("  HIT: %s" % line, flush=True)

    script.on("message", on_message)
    script.load()
    print("listening %ds on %s ..." % (a.seconds, a.pkg), flush=True)
    time.sleep(a.seconds)
    session.detach()
    print("\ncaptured %d id line(s)" % len(seen))
    for s in seen:
        print("  %s" % s)


if __name__ == "__main__":
    main()
