#!/usr/bin/env python3
"""A small RTMP server for the tests: takes one live stream after the other and writes each connection into an FLV file.

rtmp_server.py PORT FOLDER KEY [--tls CERT KEYFILE] [--drop-after SECONDS]
It refuses any other key. --drop-after cuts the first connection off, as a bad network would. What happens goes to FOLDER/log.
"""
import socket
import ssl
import struct
import sys
import threading
import time
from pathlib import Path


def amf_read(b, i=0):
    """All AMF0 values of a message."""
    out = []

    def text(i):
        n = struct.unpack(">H", b[i:i + 2])[0]
        return b[i + 2:i + 2 + n].decode(), i + 2 + n

    def value(i):
        kind = b[i]
        i += 1
        if kind == 0:
            return struct.unpack(">d", b[i:i + 8])[0], i + 8
        if kind == 1:
            return bool(b[i]), i + 1
        if kind == 2:
            return text(i)
        if kind in (3, 8):
            if kind == 8:
                i += 4
            d = {}
            while b[i:i + 3] != b"\0\0\x09":
                k, i = text(i)
                d[k], i = value(i)
            return d, i + 3
        if kind == 5:
            return None, i
        raise ValueError(f"AMF type {kind}")

    while i < len(b):
        v, i = value(i)
        out.append(v)
    return out


def amf(*values):
    out = b""
    for v in values:
        if isinstance(v, bool):
            out += bytes([1, v])
        elif isinstance(v, (int, float)):
            out += b"\0" + struct.pack(">d", v)
        elif isinstance(v, str):
            out += b"\2" + struct.pack(">H", len(v)) + v.encode()
        elif v is None:
            out += b"\5"
        else:
            out += b"\3" + b"".join(struct.pack(">H", len(k)) + k.encode() + amf(x) for k, x in v.items()) + b"\0\0\x09"
    return out


class Client:
    def __init__(self, sock, folder, key, number, drop_after, say):
        self.sock, self.folder, self.key, self.number, self.drop_after, self.say = sock, folder, key, number, drop_after, say
        self.chunk = 128
        self.file = None

    def read(self, n):
        out = b""
        while len(out) < n:
            part = self.sock.recv(n - len(out))
            if not part:
                raise ConnectionError("closed by the program")
            out += part
        return out

    def send(self, kind, body, stream=0):
        head = bytes([3]) + b"\0\0\0" + len(body).to_bytes(3, "big") + bytes([kind]) + struct.pack("<I", stream)
        out = head + body[:128]
        for i in range(128, len(body), 128):
            out += b"\xc3" + body[i:i + 128]
        self.sock.sendall(out)

    def messages(self):
        """Puts the chunks together: yields (type, time, body)."""
        state = {}
        while True:
            first = self.read(1)[0]
            form, cid = first >> 6, first & 63
            if cid == 0:
                cid = self.read(1)[0] + 64
            s = state.setdefault(cid, {"body": b"", "time": 0, "delta": 0, "size": 0, "kind": 0, "long": False})
            if form < 3:
                h = self.read((11, 7, 3)[form])
                stamp = int.from_bytes(h[:3], "big")
                if form < 2:
                    s["size"], s["kind"] = int.from_bytes(h[3:6], "big"), h[6]
                s["long"] = stamp == 0xFFFFFF
                if s["long"]:
                    stamp = int.from_bytes(self.read(4), "big")
                s["delta"] = 0 if form == 0 else stamp
                s["time"] = stamp if form == 0 else s["time"] + stamp
            else:
                if s["long"]:
                    self.read(4)
                if not s["body"]:
                    s["time"] += s["delta"]
            s["body"] += self.read(min(self.chunk, s["size"] - len(s["body"])))
            if len(s["body"]) == s["size"]:
                body, s["body"] = s["body"], b""
                if s["kind"] == 1:
                    self.chunk = int.from_bytes(body, "big")
                else:
                    yield s["kind"], s["time"], body

    def tag(self, kind, stamp, body):
        self.file.write(bytes([kind]) + len(body).to_bytes(3, "big") + (stamp & 0xFFFFFF).to_bytes(3, "big") + bytes([stamp >> 24 & 255]) + b"\0\0\0" + body)
        self.file.write((len(body) + 11).to_bytes(4, "big"))
        self.file.flush()

    def run(self):
        c = self.read(1537)
        if c[0] != 3:
            raise ConnectionError("not RTMP")
        self.sock.sendall(b"\3" + bytes(8) + b"N" * 1528 + c[1:])
        if self.read(1536)[8:] != b"N" * 1528:
            raise ConnectionError("wrong answer to the handshake")
        begun, last = None, 0
        for kind, stamp, body in self.messages():
            if kind == 20:
                name, number, *rest = amf_read(body)
                if name == "connect":
                    self.say(f"connect app={rest[0]['app']} tcUrl={rest[0].get('tcUrl')}")
                    self.send(5, (2500000).to_bytes(4, "big"))
                    self.send(6, (2500000).to_bytes(4, "big") + b"\2")
                    self.send(20, amf("_result", number, {"fmsVer": "TEST/1"}, {"level": "status", "code": "NetConnection.Connect.Success", "description": "ok"}))
                elif name == "createStream":
                    self.send(20, amf("_result", number, None, 1))
                elif name == "publish":
                    if rest[1] != self.key:
                        self.say("refused: wrong key")
                        self.send(20, amf("onStatus", 0, None, {"level": "error", "code": "NetStream.Publish.BadName", "description": f"unknown key {rest[1]}"}), 1)
                        time.sleep(0.5)
                        return
                    self.say(f"publish {self.number}")
                    self.file = open(self.folder / f"live-{self.number}.flv", "wb")
                    self.file.write(b"FLV\1\5\0\0\0\x09\0\0\0\0")
                    self.send(4, b"\0\6" + b"ping")
                    self.send(20, amf("onStatus", 0, None, {"level": "status", "code": "NetStream.Publish.Start", "description": "go"}), 1)
                    begun = time.time()
                elif name in ("deleteStream", "FCUnpublish"):
                    self.say(name)
            elif kind == 4 and body[:2] == b"\0\7":
                self.say("pong " + body[2:].decode())
            elif kind in (8, 9, 18) and self.file:
                if kind == 18 and b"@setDataFrame" in body[:20]:
                    body = body[16:]
                if stamp < last:
                    self.say(f"BACKWARDS by {last - stamp} ms")  # the services want sound and pictures sorted by time
                last = max(last, stamp)
                self.tag(kind, stamp, body)
            if begun and self.drop_after and time.time() - begun > self.drop_after:
                self.say(f"cut off {self.number}")
                return


def serve(port, folder, key, tls=None, drop_after=0):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    began = time.time()

    def say(text):
        with open(folder / "log", "a") as f:
            f.write(f"{time.time() - began:.1f} {text}\n")

    s = socket.create_server(("0.0.0.0", port))
    context = None
    if tls:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*tls)

    def handle(sock, number):
        client = None
        try:
            if context:
                sock = context.wrap_socket(sock, server_side=True)
                say(f"secure {sock.version()}")
            client = Client(sock, folder, key, number, drop_after if number == 1 else 0, say)
            client.run()
        except (OSError, ValueError, IndexError, KeyError) as e:
            say(f"end {number}: {type(e).__name__} {e}")
        finally:
            if client and client.file:
                client.file.close()
            sock.close()

    def loop():
        number = 0
        while True:
            sock, _ = s.accept()
            number += 1
            threading.Thread(target=handle, args=(sock, number), daemon=True).start()

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    a = sys.argv[1:]
    pair = (a[a.index("--tls") + 1], a[a.index("--tls") + 2]) if "--tls" in a else None
    serve(int(a[0]), a[1], a[2], pair, float(a[a.index("--drop-after") + 1]) if "--drop-after" in a else 0).join()
