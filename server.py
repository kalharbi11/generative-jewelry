# -*- coding: utf-8 -*-
"""
Ring server: runs rock_ring.build_ring() and sends the mesh to the web page.

Folder:   rock_ring.py    (design "rock", unchanged)
          desert_ring.py  (design "desert", needs numpy)
          server.py       (this file)
          index.html
Run:      python server.py      (or:  pypy server.py  - same file, faster)
          then open http://localhost:8000
          The Cloudflare Tunnel points at this same address.

Rock: standard library only, CPython or PyPy.
Desert: needs numpy (pip install numpy). If the interpreter running the
server has no numpy (PyPy often doesn't), Desert reports that on the page
and Rock keeps working.

Endpoints
  GET  /           index.html
  GET  /params?design=rock|desert
                   the five controls, the seed names and the ring size range
                   of that design, plus the list of designs
  POST /generate   JSON {"client": "...", "design": "rock",
                         "params": {"form": 50, ..., "cuts_seed": 2, "ring_size": 8.5}}
                   -> binary mesh, one of two layouts:
                      grid    (rock):   int32 nt, int32 M, int32 flip, float32 xyz * nt*M
                      indexed (desert): int32 -2, int32 nv, int32 nq,
                                        float32 xyz * nv, uint32 quad * nq
                   header X-Info = the script's info JSON (url-encoded)
                   The mesh is a fixed nt x M quad grid, so the page builds the
                   faces itself and only the positions travel over the network.
  POST /export     same body -> binary STL (mm) at production quality (0.12 mm).
                   A copy plus its info JSON is saved in the exports folder.
"""

import array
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

# ---- designs: name -> module with the rock_ring API
DESIGNS = {"rock": rock_ring}
DESIGN_ORDER = ["rock", "desert"]
DESIGN_LABEL = {"rock": "Rock", "desert": "Desert"}
DESIGN_ERR = {}
try:
    import desert_ring  # noqa: E402
    DESIGNS["desert"] = desert_ring
except Exception as _e:   # e.g. no numpy under PyPy
    DESIGN_ERR["desert"] = "%s: %s" % (type(_e).__name__, _e)


def design_of(name):
    name = str(name or "rock").lower()
    if name in DESIGNS:
        return name, DESIGNS[name]
    if name in DESIGN_ERR:
        raise ValueError("design '%s' is not available on this server: %s" % (name, DESIGN_ERR[name]))
    raise ValueError("unknown design '%s'" % name)


def allowed(mod):
    return set(mod.CONTROLS) | set(mod.SEEDS) | {"ring_size"}


HOST = "127.0.0.1"   # local only; the tunnel connects here
PORT = int(os.environ.get("PORT", "8000"))
# mesh quality (fixed, not a customer control): 0 preview 0.32 mm, 1 standard 0.20 mm.
# PyPy solves quality 1 in ~0.2 s, faster than CPython does quality 0, so use it there.
QUALITY = {
    "rock": 1 if sys.implementation.name == "pypy" else 0,
    "desert": 0,          # 0.17 mm voxels, ~1-2 s per change (numpy)
}

LOCK = threading.Lock()   # build_ring() and its caches are single-threaded
REG = threading.Lock()    # guards LATEST / COUNTER (never held during a solve)
STAGES = {}               # stage caches, one per design
RESULTS = rock_ring._LRU(32)   # finished meshes: moving a slider back is instant
LATEST = {}               # browser id -> newest request number
COUNTER = [0]


EXPORT_QUALITY = 2        # production resolution (rock 0.12 mm, desert 0.08 mm voxels)
EXPORT_STAGES = {}        # separate caches, so exports don't evict the live view's stages
EXPORT_DIR = os.path.join(HERE, "exports")


def is_grid(out):
    return "nt" in out and "M" in out


def stl_bytes(out):
    """binary STL in mm, triangles wound outward"""
    if not is_grid(out):
        return desert_ring.stl_bytes(out)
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
    if not is_grid(out):
        import numpy as np
        V = np.ascontiguousarray(out["verts"], "<f4")
        F = np.ascontiguousarray(out["faces"], "<u4")
        return struct.pack("<iii", -2, len(V), len(F)) + V.tobytes() + F.tobytes()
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
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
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
            q = urllib.parse.parse_qs(self.path.partition("?")[2])
            designs = [dict(name=n, label=DESIGN_LABEL.get(n, n.capitalize()),
                            available=n in DESIGNS, error=DESIGN_ERR.get(n))
                       for n in DESIGN_ORDER if n in DESIGNS or n in DESIGN_ERR]
            try:
                dname, mod = design_of((q.get("design") or ["rock"])[0])
            except ValueError as e:
                return self._send(400, str(e).encode("utf-8"))
            spec = dict(design=dname, designs=designs, controls=list(mod.CONTROLS),
                        seeds=list(mod.SEEDS), ring_size=mod.RING_SIZE, version=mod.VERSION)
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
            dname, mod = design_of(req.get("design"))
            # the five controls, their seeds and the ring size; quality is ours.
            # map_controls() clamps and cleans every value.
            ok = allowed(mod)
            args = dict((k, v) for k, v in raw.items() if k in ok)
            args["quality"] = QUALITY.get(dname, 0)
            _P, used = mod.map_controls(**args)
            key = (dname,) + tuple(sorted(used.items()))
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
                    stages = STAGES.setdefault(dname, {})
                    out, info = mod.build_ring(cache=stages, **args)
                    if out is None:
                        print("build_ring error: %s" % info.get("error"))
                        stages.clear()
                        return self._send(500, json.dumps(info).encode("utf-8"), "application/json")
                    body = mesh_bytes(out)
                except Exception:
                    traceback.print_exc()
                    STAGES.pop(dname, None)
                    return self._send(500, b"generate failed, see server console")
                info.pop("resolved", None)
                info["cached"] = False
                info["design"] = dname
                RESULTS.put(key, (body, info))
            ms = int((time.time() - t0) * 1000)
        print("%5d ms  %s  %s%s" % (ms, dname, " ".join("%s=%s" % kv for kv in sorted(args.items())),
                                "  (cached)" if info.get("cached") else ""))
        self._send(200, body, "application/octet-stream",
                   {"X-Info": urllib.parse.quote(json.dumps(info))})

    def export(self):
        """same controls as /generate, built at production resolution, sent as
        a binary STL (mm) and also saved in the exports folder"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10000:
                return self._send(413, b"too large")
            req = json.loads(self.rfile.read(n) or b"{}")
            raw = req.get("params") or {}
            dname, mod = design_of(req.get("design"))
            ok = allowed(mod)
            args = dict((k, v) for k, v in raw.items() if k in ok)
            args["quality"] = EXPORT_QUALITY
            _P, used = mod.map_controls(**args)
        except Exception as e:
            return self._send(400, ("bad request: %s" % e).encode("utf-8"))
        with LOCK:
            t0 = time.time()
            try:
                stages = EXPORT_STAGES.setdefault(dname, {})
                out, info = mod.build_ring(cache=stages, **args)
                if out is None:
                    stages.clear()
                    return self._send(500, json.dumps(info).encode("utf-8"), "application/json")
                body = stl_bytes(out)
            except Exception:
                traceback.print_exc()
                EXPORT_STAGES.pop(dname, None)
                return self._send(500, b"export failed, see server console")
            ms = int((time.time() - t0) * 1000)
        name = "%s_US%s_%s_seeds%s.stl" % (
            dname, ("%g" % used["ring_size"]).replace(".", "p"),
            "_".join("%s%d" % (c[:2].upper(), used[c]) for c in mod.CONTROLS),
            "-".join("%d" % used[s_] for s_ in mod.SEEDS))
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
        rock_ring.build_ring(cache=STAGES.setdefault("rock", {}), quality=QUALITY["rock"],
                             form=v, mass=100 - v, flow=v, shards=v, cuts=v)
    if "desert" in DESIGNS:
        desert_ring.build_ring(cache=STAGES.setdefault("desert", {}), quality=QUALITY["desert"])
    print("warmed up in %.1f s" % (time.time() - t))


if __name__ == "__main__":
    warm_up()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    impl = sys.implementation.name
    print("Ring server (%s, %s) on http://localhost:%d   (Ctrl+C to stop)" % (
        impl, ", ".join(m.VERSION for m in DESIGNS.values()), PORT))
    for n_, e_ in DESIGN_ERR.items():
        print("  design '%s' is off: %s" % (n_, e_))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
