#!/usr/bin/env python3
"""Test the live stream of NEX Studio without a phone or Windows. Needs javac, ffmpeg and openssl.

test_live.py                the Android version; its network part is plain Java
test_live.py PROGRAM ...    the Windows version: tests/apps/live/live_test.cpp, for example under Wine (trusts no test certificate)
"""
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import rtmp_server

root = Path(__file__).resolve().parents[2]
tmp = Path(tempfile.mkdtemp())
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[:400] if detail else ''}", flush=True)


program = sys.argv[1:]
src = root / "apps/studio-android/src/os/nex/studio"
if not program:
    subprocess.run(["javac", "-Xlint:all", "-Werror", "--release", "11", "-d", str(tmp / "c"), str(src / "Rtmp.java"), str(src / "Live.java"), str(root / "tests/apps/live/LiveTest.java")], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-t", "20", "-c:v", "libx264", "-preset", "veryfast", "-bf", "0", "-g", "30",
                "-b:v", "2M", "-x264-params", "aud=1", "-pix_fmt", "yuv420p", str(tmp / "v.h264")], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:sample_rate=48000", "-t", "20", "-ac", "2", "-c:a", "aac", str(tmp / "a.aac")], check=True)
for name in ("localhost", "somebody.else"):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
                    "-keyout", str(tmp / f"{name}.key"), "-out", str(tmp / f"{name}.crt")], check=True, capture_output=True)
subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "a", "-file", str(tmp / "localhost.crt"), "-keystore", str(tmp / "trust"), "-storepass", "changeit"], check=True, capture_output=True)
subprocess.run(["keytool", "-importcert", "-noprompt", "-alias", "b", "-file", str(tmp / "somebody.else.crt"), "-keystore", str(tmp / "trust"), "-storepass", "changeit"], check=True, capture_output=True)
KEY = "abcd-secret-1234"


def run(url, seconds, key=KEY, trust=False):
    more = [f"-Djavax.net.ssl.trustStore={tmp / 'trust'}", "-Djavax.net.ssl.trustStorePassword=changeit"] if trust else []
    command = [*(program or ["java", *more, "-cp", str(tmp / "c"), "os.nex.studio.LiveTest"]), url, key, str(tmp / "v.h264"), str(tmp / "a.aac"), "30", str(seconds)]
    with tempfile.TemporaryFile("w+", dir=tmp) as f:  # not a pipe: Wine leaves programs behind that hold it open
        subprocess.run(command, stdout=f, stderr=f, timeout=seconds + 60, env={k: v for k, v in os.environ.items() if "JAVA" not in k or "OPTIONS" not in k})
        f.seek(0)
        return f.read()


def info(file):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-v", "info", "-i", str(file), "-f", "null", "-"], capture_output=True, text=True).stderr
    t = re.findall(r"time=(\d+):(\d+):([\d.]+)", r)
    seconds = int(t[-1][1]) * 60 + float(t[-1][2]) if t else 0
    bad = [line for line in r.splitlines() if re.search("error|invalid|corrupt|missing|non.monoton", line, re.I)]
    return {"seconds": seconds, "h264": "Video: h264" in r, "aac": "Audio: aac" in r, "bad": bad[:3]}


def plain():
    rtmp_server.serve(19351, tmp / "plain", KEY)
    r = run("rtmp://127.0.0.1:19351/live2", 8)
    log = (tmp / "plain/log").read_text()
    i = info(tmp / "plain/live-1.flv")
    return [("the server gets the live stream", i["h264"] and i["aac"] and abs(i["seconds"] - 8) < 1.2 and not i["bad"], f"{i} {r}"),
            ("the app of the address and the ping are right", "app=live2 tcUrl=rtmp://127.0.0.1:19351/live2" in log and "pong ping" in log, log),
            ("sound and pictures come sorted by time", "BACKWARDS" not in log, log),
            ("it says goodbye", "deleteStream" in log, log)]


def other():
    """The same against a server that others have written."""
    out = tmp / "other.flv"
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-listen", "1", "-i", "rtmp://127.0.0.1:19352/live/x", "-c", "copy", str(out)], stdin=subprocess.DEVNULL)
    time.sleep(1)
    r = run("rtmp://127.0.0.1:19352/live", 6, "x")
    p.wait(15)
    i = info(out)
    return [("ffmpeg as the server gets the stream too", i["h264"] and i["aac"] and i["seconds"] > 4 and not i["bad"], f"{i} {r}")]


def cut():
    rtmp_server.serve(19353, tmp / "cut", KEY, drop_after=4)
    r = run("rtmp://127.0.0.1:19353/live", 14)
    a, b = info(tmp / "cut/live-1.flv"), info(tmp / "cut/live-2.flv")
    return [("a lost connection comes back by itself", 2 < a["seconds"] < 6 and 5 < b["seconds"] < 11 and not b["bad"] and " state 2 " in r, f"{a} {b} {r}")]


def refused():
    rtmp_server.serve(19354, tmp / "refused", KEY)
    r = run("rtmp://127.0.0.1:19354/live", 8, "wrong-key-777")
    text = r
    return [("a wrong key ends at once with the reason", "end state 3 unknown key ***" in text, text), ("the key is never shown", "wrong-key-777" not in text, "")]


def secure():
    rtmp_server.serve(19355, tmp / "tls", KEY, tls=(str(tmp / "localhost.crt"), str(tmp / "localhost.key")))
    rtmp_server.serve(19356, tmp / "tls2", KEY, tls=(str(tmp / "somebody.else.crt"), str(tmp / "somebody.else.key")))
    if not program:
        r = run("rtmps://localhost:19355/live", 6, trust=True)
        i = info(tmp / "tls/live-1.flv")
    out = [] if program else [("RTMPS works", i["h264"] and i["aac"] and i["seconds"] > 4 and "secure TLS" in (tmp / "tls/log").read_text(), f"{i} {r}")]
    r = run("rtmps://localhost:19355/live", 6)
    out.append(("a certificate nobody vouches for is refused", "end state 3 TLS" in r and "publish 2" not in (tmp / "tls/log").read_text(), r))
    r = run("rtmps://localhost:19356/live", 6, trust=True)
    out.append(("the certificate of another server is refused", "end state 3 TLS" in r and not list((tmp / "tls2").glob("*.flv")), r))
    return out


def frozen():
    """A network that takes nothing any more, without closing."""
    import socket
    import threading
    import struct
    rtmp_server.serve(19357, tmp / "frozen", KEY)
    hold = threading.Event()
    gate = socket.create_server(("127.0.0.1", 19358))

    def pipe(a, b, stop_at):
        begun = time.time()
        try:
            while True:
                if stop_at and time.time() - begun > stop_at:
                    hold.wait(60)
                d = a.recv(8192)
                if not d:
                    break
                b.sendall(d)
        except OSError:
            pass

    def loop():
        n = 0
        while True:
            c, _ = gate.accept()
            n += 1
            c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
            s = socket.create_connection(("127.0.0.1", 19357))
            threading.Thread(target=pipe, args=(c, s, 3 if n == 1 else 0), daemon=True).start()
            threading.Thread(target=pipe, args=(s, c, 0), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    r = run("rtmp://127.0.0.1:19358/live", 34)
    b = info(tmp / "frozen/live-2.flv") if (tmp / "frozen/live-2.flv").exists() else {}
    return [("a network that hangs is noticed, and the stream goes on", b.get("seconds", 0) > 3 and " state 2 " in r, f"{b} {r}")]


def wrong():
    a, b = run("https://example.invalid/x", 2), run("rtmp://127.0.0.1:19359/live", 3)
    return [("a wrong address is explained", a.startswith("address: "), a), ("no server there ends at once", "end state 3" in b, b)]


with concurrent.futures.ThreadPoolExecutor() as pool:
    for job in [pool.submit(f) for f in (plain, other, cut, refused, secure, frozen, wrong)]:
        for line in job.result():
            check(*line)
shutil.rmtree(tmp, ignore_errors=True)
print("all tests passed" if not fails else f"{fails} failed")
sys.exit(bool(fails))
