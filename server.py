# -*- coding: utf-8 -*-
"""
Ring server: runs rock_ring.build_ring() and sends the mesh to the web page.

Folder:   rock_ring.py  (your website ring script, unchanged)
          server.py     (this file)
          index.html
Run:      python server.py      (or:  pypy server.py  - same file, faster)
          then open http://localhost:8000
          The Cloudflare Tunnel points at this same address.

Standard library only, no packages to install. Works on CPython and PyPy.

Endpoints
  GET  /           index.html
  GET  /params     the five controls, the seed names and the ring size range
  POST /generate   JSON {"client": "...", "params": {"form": 50, ..., "cuts_seed": 2,
                                                     "ring_size": 8.5}}
                   -> binary mesh: int32 nt, int32 M, int32 flip,
                      then float32 xyz * nt*M
                   header X-Info = the script's info JSON (url-encoded)
                   The mesh is a fixed nt x M quad grid, so the page builds the
                   faces itself and only the positions travel over the network.
  POST /export     same body -> binary STL (mm) at production quality (0.12 mm).
                   A copy plus its info JSON is saved in the exports folder.
"""

import array
import hmac
import json
import os
import struct
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rock_ring  # noqa: E402

HOST = os.environ.get("HOST", "127.0.0.1")   # local only; the tunnel connects here
PORT = int(os.environ.get("PORT", "8000"))
# STL export lock: when EXPORT_KEY is set, /export needs the header
# X-Export-Key with the same value (the page sends it when opened with
# ?studio=<key>). Unset = open, as before (fine on your own computer).
EXPORT_KEY = os.environ.get("EXPORT_KEY", "")
# mesh quality (fixed, not a customer control): 0 preview 0.32 mm, 1 standard 0.20 mm.
# PyPy solves quality 1 in ~0.2 s, faster than CPython does quality 0, so use it there.
QUALITY = 1 if sys.implementation.name == "pypy" else 0
ALLOWED = set(rock_ring.CONTROLS) | set(rock_ring.SEEDS) | {"ring_size"}

LOCK = threading.Lock()   # build_ring() and its caches are single-threaded
REG = threading.Lock()    # guards LATEST / COUNTER (never held during a solve)
STAGES = {}               # the script's stage cache
RESULTS = rock_ring._LRU(32)   # finished meshes: moving a slider back is instant
LATEST = {}               # browser id -> newest request number
COUNTER = [0]


EXPORT_QUALITY = 2        # 0.12 mm: the script's production resolution
EXPORT_STAGES = {}        # separate cache, so exports don't evict the live view's stages
EXPORT_DIR = os.path.join(HERE, "exports")


def stl_bytes(out):
    """binary STL in mm, triangles wound outward"""
    verts, faces = out["verts"], out["faces"]
    flip = is_flipped(out)
    buf = bytearray()
    buf += b"rock ring".ljust(80, b" ")
    buf += struct.pack("<I", 2 * len(faces))
    pack = struct.Struct("<12fH").pack
    for (a, b, c, d) in faces:
        for tri in ((a, b, c), (a, c, d)):
            p, q, r = (verts[k] for k in (tri[::-1] if flip else tri))
            n = rock_ring.v_norm(rock_ring.v_cross((q[0] - p[0], q[1] - p[1], q[2] - p[2]),
                                                   (r[0] - p[0], r[1] - p[1], r[2] - p[2])))
            buf += pack(n[0], n[1], n[2], p[0], p[1], p[2], q[0], q[1], q[2], r[0], r[1], r[2], 0)
    return bytes(buf)


def is_flipped(out):
    """True if the grid's faces wind inward (signed volume of a sample of faces)"""
    nt, M = out["nt"], out["M"]
    verts = out["verts"]
    vol = 0.0
    for i in range(nt):
        i2 = (i + 1) % nt
        for j in range(0, M, 4):
            j2 = (j + 1) % M
            A, B, C, D = verts[i * M + j], verts[i * M + j2], verts[i2 * M + j2], verts[i2 * M + j]
            for (p, q, r) in ((A, B, C), (A, C, D)):
                vol += (p[0] * (q[1] * r[2] - q[2] * r[1]) - p[1] * (q[0] * r[2] - q[2] * r[0]) +
                        p[2] * (q[0] * r[1] - q[1] * r[0]))
    return vol < 0


def mesh_bytes(out):
    nt, M = out["nt"], out["M"]
    verts = out["verts"]
    head = array.array("i", [nt, M, 1 if is_flipped(out) else 0])
    pos = array.array("f", [c for v in verts for c in v])
    if sys.byteorder != "little":
        head.byteswap()
        pos.byteswap()
    return head.tobytes() + pos.tobytes()


class Handler(BaseHTTPRequestHandler):
    server_version = "RingServer/2"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Export-Key")
        self.send_header("Access-Control-Expose-Headers", "X-Info, Content-Disposition")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path == "/params":
            spec = dict(controls=list(rock_ring.CONTROLS), seeds=list(rock_ring.SEEDS),
                        ring_size=rock_ring.RING_SIZE, version=rock_ring.VERSION)
            self._send(200, json.dumps(spec).encode("utf-8"), "application/json")
        elif path == "/health":
            self._send(200, b"ok")
        else:
            self._send(404, b"not found")

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/export":
            return self.export()
        if path != "/generate":
            return self._send(404, b"not found")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10000:
                return self._send(413, b"too large")
            req = json.loads(self.rfile.read(n) or b"{}")
            client = str(req.get("client", ""))[:64]
            raw = req.get("params") or {}
            if not isinstance(raw, dict):
                raise ValueError("params must be an object")
            # the five controls, their seeds and the ring size; quality is ours.
            # map_controls() clamps and cleans every value.
            args = dict((k, v) for k, v in raw.items() if k in ALLOWED)
            args["quality"] = QUALITY
            _P, used = rock_ring.map_controls(**args)
            key = tuple(sorted(used.items()))
        except Exception as e:
            return self._send(400, ("bad request: %s" % e).encode("utf-8"))

        with REG:
            COUNTER[0] += 1
            me = COUNTER[0]
            LATEST[client] = me
        with LOCK:
            # a newer request from the same browser arrived while we waited: skip
            if LATEST.get(client) != me:
                return self._send(204)
            hit = RESULTS.get(key)
            t0 = time.time()
            if hit is not None:
                body, info = hit
                info = dict(info, cached=True, ms=0)
            else:
                try:
                    out, info = rock_ring.build_ring(cache=STAGES, **args)
                    if out is None:
                        print("build_ring error: %s" % info.get("error"))
                        STAGES.clear()
                        return self._send(500, json.dumps(info).encode("utf-8"), "application/json")
                    body = mesh_bytes(out)
                except Exception:
                    traceback.print_exc()
                    STAGES.clear()
                    return self._send(500, b"generate failed, see server console")
                info.pop("resolved", None)
                info["cached"] = False
                RESULTS.put(key, (body, info))
            ms = int((time.time() - t0) * 1000)
        print("%5d ms  %s%s" % (ms, " ".join("%s=%s" % kv for kv in sorted(args.items())),
                                "  (cached)" if info.get("cached") else ""))
        self._send(200, body, "application/octet-stream",
                   {"X-Info": urllib.parse.quote(json.dumps(info))})

    def export(self):
        """same controls as /generate, built at production resolution, sent as
        a binary STL (mm) and also saved in the exports folder"""
        if EXPORT_KEY and not hmac.compare_digest(
                (self.headers.get("X-Export-Key") or "").encode("utf-8"), EXPORT_KEY.encode("utf-8")):
            return self._send(403, b"export key required")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10000:
                return self._send(413, b"too large")
            raw = (json.loads(self.rfile.read(n) or b"{}").get("params")) or {}
            args = dict((k, v) for k, v in raw.items() if k in ALLOWED)
            args["quality"] = EXPORT_QUALITY
            _P, used = rock_ring.map_controls(**args)
        except Exception as e:
            return self._send(400, ("bad request: %s" % e).encode("utf-8"))
        with LOCK:
            t0 = time.time()
            try:
                out, info = rock_ring.build_ring(cache=EXPORT_STAGES, **args)
                if out is None:
                    EXPORT_STAGES.clear()
                    return self._send(500, json.dumps(info).encode("utf-8"), "application/json")
                body = stl_bytes(out)
            except Exception:
                traceback.print_exc()
                EXPORT_STAGES.clear()
                return self._send(500, b"export failed, see server console")
            ms = int((time.time() - t0) * 1000)
        name = "ring_US%s_F%d_C%d_FL%d_M%d_S%d_seeds%d-%d-%d-%d-%d.stl" % (
            ("%g" % used["ring_size"]).replace(".", "p"),
            used["form"], used["cuts"], used["flow"], used["mass"], used["shards"],
            used["form_seed"], used["cuts_seed"], used["flow_seed"], used["mass_seed"],
            used["shards_seed"])
        try:
            os.makedirs(EXPORT_DIR, exist_ok=True)
            with open(os.path.join(EXPORT_DIR, name), "wb") as f:
                f.write(body)
            info.pop("resolved", None)
            with open(os.path.join(EXPORT_DIR, name[:-4] + ".json"), "w") as f:
                json.dump(info, f, indent=1)
        except Exception:
            traceback.print_exc()
        print("%5d ms  EXPORT %s  (%d triangles, %.1f MB)" % (
            ms, name, 2 * len(out["faces"]), len(body) / 1e6))
        self._send(200, body, "model/stl", {
            "Content-Disposition": 'attachment; filename="%s"' % name,
            "X-Info": urllib.parse.quote(json.dumps(info)),
        })


def warm_up():
    """a few throwaway solves so the first customer doesn't wait for the JIT"""
    t = time.time()
    for v in (30, 70, 50):
        rock_ring.build_ring(cache=STAGES, quality=QUALITY, form=v, mass=100 - v,
                             flow=v, shards=v, cuts=v)
    print("warmed up in %.1f s" % (time.time() - t))


if __name__ == "__main__":
    warm_up()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    impl = sys.implementation.name
    print("Ring server (%s, %s) on http://localhost:%d   (Ctrl+C to stop)%s" % (
        impl, rock_ring.VERSION, PORT, "   [STL export locked]" if EXPORT_KEY else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
