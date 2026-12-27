"""Heat governor: a tiny HTTP proxy between Claude Code and llama-server. Before each model request it reads the
laptop's main thermal sensor; above HOT it holds the request until the sensor is back under COOL. Software only:
no fan, power or ASUS setting changes. Keeps sustained Qwen runs under the ASUS auto-sleep trigger.

  python heat_governor.py [--listen 8092] [--upstream http://127.0.0.1:8091] [--hot 72] [--cool 62]
Log: %USERPROFILE%\\colleague\\heat_governor.log (one line per request and per cool-down).
"""
from __future__ import annotations

import argparse
import datetime as dt
import http.client
import http.server
import os
import subprocess
import time
import urllib.parse

LOG = os.path.join(os.path.expanduser("~"), "colleague", "heat_governor.log")
MAX_WAIT_S = 1800  # never hold one request longer than 30 min
PS = ("(Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation | "
      "Where-Object Name -like '*THRM*').HighPrecisionTemperature")


def temp_c() -> float:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", PS],  # noqa: S603,S607
                       capture_output=True, text=True, timeout=30, check=True)
    return int(r.stdout.strip().splitlines()[0]) / 10 - 273.15


def log(msg: str) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%H:%M:%S} {msg}\n")


def cool_down(hot: float, cool: float) -> None:
    t = temp_c()
    if t < hot:
        return
    log(f"hot {t:.0f} C: holding until {cool:.0f} C")
    start = time.monotonic()
    while t >= cool and time.monotonic() - start < MAX_WAIT_S:
        time.sleep(10)
        t = temp_c()
    log(f"resumed at {t:.0f} C after {time.monotonic() - start:.0f} s")


def make_handler(upstream: str, hot: float, cool: float):
    up = urllib.parse.urlparse(upstream)

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _proxy(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.command == "POST":
                cool_down(hot, cool)
            c = http.client.HTTPConnection(up.hostname, up.port, timeout=1800)
            hdrs = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length")}
            c.request(self.command, self.path, body=body, headers=hdrs)
            r = c.getresponse()
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:  # stream through (SSE) in chunks as they arrive
                chunk = r.read1(65536)
                if not chunk:
                    break
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            c.close()
            if self.command == "POST":
                log(f"{self.path} {r.status}")

        do_GET = do_POST = _proxy

        def log_message(self, *a) -> None:  # quiet console
            pass

    return H


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=8092)
    ap.add_argument("--upstream", default="http://127.0.0.1:8091")
    ap.add_argument("--hot", type=float, default=72.0)
    ap.add_argument("--cool", type=float, default=62.0)
    a = ap.parse_args()
    log(f"start: {a.listen} -> {a.upstream}, hot {a.hot} cool {a.cool}, now {temp_c():.0f} C")
    http.server.ThreadingHTTPServer(("127.0.0.1", a.listen), make_handler(a.upstream, a.hot, a.cool)).serve_forever()


if __name__ == "__main__":
    main()
