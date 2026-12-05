#!/usr/bin/env python3
"""burst.py - HTTP/2 synchronized burst (2-3 identical requests, one release).

Desk-prep tool for OneDoc Session 2 / D2 (slot race). TEST-DAY ONLY: never
run against api.onedoc.ch from the desk. A burst of 2-3 sent as ONE release
is one instant of traffic - inside the 2 req/s pacing default.

Method (last-byte sync, per hunt-race-condition note): one h2 connection,
every stream's headers staged and flushed, every stream's FINAL body byte
held back, then all END_STREAM data frames released in a single sendall().
Server dispatches all streams to workers within microseconds.

Prereq (desk day): confirm the target negotiates h2 (curl -sI --http2).
If it does not, burst.py is the wrong tool - use two paced requests via a
gate script instead and say so in the session plan.

Usage:
  python3 burst.py --url https://api.example/v0/... \\
      --header "X-Token: uid.token" \\
      --header "Content-Type: application/json" \\
      --body-file body.json --count 3 --out ../captures/D2

All streams send the SAME body (the captured book request). Distinguish
guests by the per-stream header override: --header-per-stream "Name: value"
is appended to stream 1, 2, 3 in order (e.g. distinct X-Token per guest).
"""
import argparse
import socket
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.events import DataReceived, ResponseReceived, StreamEnded


def run(url: str, count: int, headers: list, per_stream: list,
        body: bytes, out: Path) -> int:
    u = urlsplit(url)
    if u.scheme != "https":
        print("refuse: https only"); return 1
    ctx = ssl.create_default_context()
    ctx.set_alpn_protocols(["h2"])
    sock = socket.create_connection((u.hostname, u.port or 443), timeout=15)
    tls = ctx.wrap_socket(sock, server_hostname=u.hostname)
    if tls.selected_alpn_protocol() != "h2":
        print(f"refuse: server negotiated "
              f"{tls.selected_alpn_protocol()!r}, not h2"); return 1

    conn = H2Connection(config=H2Configuration(client_side=True))
    conn.initiate_connection()
    tls.sendall(conn.data_to_send())

    base = [(":method", "POST"), (":scheme", "https"),
            (":authority", u.netloc), (":path", u.path or "/")]
    base += [tuple(h.split(":", 1)) for h in headers]

    streams = []
    for i in range(count):
        sid = conn.get_next_available_stream_id()
        hdrs = list(base)
        if i < len(per_stream):
            hdrs.append(tuple(per_stream[i].split(":", 1)))
        conn.send_headers(sid, hdrs, end_stream=False)
        streams.append(sid)
    tls.sendall(conn.data_to_send())          # stage all headers

    held = b""                                # ONE buffer, ONE write
    for sid in streams:
        conn.send_data(sid, body[-1:], end_stream=True)
        held += conn.data_to_send()
    t0 = time.monotonic()
    tls.sendall(held)                         # the synchronized release

    results = {sid: {"status": None, "body": b""} for sid in streams}
    tls.settimeout(15.0)
    while any(results[s]["status"] is None for s in streams):
        data = tls.recv(65535)
        if not data:
            break
        for ev in conn.receive_data(data):
            if isinstance(ev, ResponseReceived):
                for k, v in ev.headers:
                    if k == b":status":
                        results[ev.stream_id]["status"] = v.decode()
            elif isinstance(ev, DataReceived):
                results[ev.stream_id]["body"] += ev.data
            elif isinstance(ev, StreamEnded):
                if results[ev.stream_id]["status"] is None:
                    results[ev.stream_id]["status"] = "?"
    print(f"burst of {count} released in one sendall "
          f"({time.monotonic() - t0:.3f}s ago)")
    out.mkdir(parents=True, exist_ok=True)
    for i, sid in enumerate(streams, 1):
        r = results[sid]
        (out / f"burst-response-{i:02d}.txt").write_text(
            f"stream {sid} status {r['status']}\n\n"
            f"{r['body'].decode(errors='replace')}", encoding="utf-8")
        print(f"  [{i}] stream {sid} -> {r['status']} "
              f"({len(r['body'])} bytes) -> burst-response-{i:02d}.txt")
    tls.close()
    statuses = [results[s]["status"] for s in streams]
    hits = sum(1 for s in statuses if s and s.startswith("2"))
    print(f"2xx count: {hits}/{count}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--count", type=int, default=3, choices=(2, 3))
    ap.add_argument("--header", action="append", default=[])
    ap.add_argument("--header-per-stream", action="append", default=[],
                    help="extra header for stream 1, 2, 3 in order")
    ap.add_argument("--body-file", required=True)
    ap.add_argument("--out", default="captures/burst")
    a = ap.parse_args()
    return run(a.url, a.count, a.header, a.header_per_stream,
               Path(a.body_file).read_bytes(), Path(a.out))


if __name__ == "__main__":
    sys.exit(main())
