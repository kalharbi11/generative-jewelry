# -*- coding: utf-8 -*-
"""
Rock field preview: runs rock_field.generate() and shows it in the browser.

Folder:   rock_field.py        (the same file you paste into Grasshopper)
          cnc_relief.py
          rockfield_server.py  (this file, was preview_server.py)
          rockfield.html       (was preview.html)
          (on the ring server: the repo's top folder, next to server.py)
Run:      python rockfield_server.py     then open http://localhost:8010
Needs:    numpy  (python3 -m pip install numpy, or apt install python3-numpy)

On the ring server: server.py starts this file by itself (regular python3,
port 8010) and passes https://<site>/rockfield/... through to it, so you never
start it by hand there.

Size limit: a public server has little memory (the 0.05 in voxel setting needs
~1.6 GB). The voxel count is capped (FIELD_MAX_VOXELS, default 1.5 million,
about 300 MB; exports FIELD_MAX_EXPORT_VOXELS, default 4 million). Above it the
voxel size is made coarser and the status line says so. Set both to 0 on your
own computer for no limit.

STL export lock: when EXPORT_LOCKED=1 (set by server.py when the ring site has
an EXPORT_KEY), the page hides Export unless opened with ?studio=<key>, and
server.py checks the key before an export reaches this file.

Endpoints
  GET  /           preview.html
  GET  /params     the slider table from rock_field.PARAMS
  GET  /progress   {"stage": "honeycomb", "i": 3, "n": 7, "t": 1.2} while solving
  POST /generate   {"client": "...", "params": {...}}
                   -> int32 nv, int32 nq, float32 xyz * nv, int32 quad * nq
                   header X-Info = report text (url-encoded)
  POST /export     {"params": {...}, "res": 0.06} -> binary STL (inches), also
                   saved with its settings JSON in ./exports
"""

import json
import math
import os
import struct
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rock_field  # noqa: E402
import cnc_relief  # noqa: E402

PORT = int(os.environ.get("PORT", "8010"))
HOST = os.environ.get("HOST", "127.0.0.1")
LOCK = threading.Lock()          # one solve at a time
REG = threading.Lock()
CACHE = {}                       # stage cache for the live view
EXPORT_CACHE = {}                # separate, so exports don't evict the live stages
LATEST = {}                      # client -> newest request number
COUNTER = [0]
PROG = {"stage": "", "i": 0, "n": 0, "t0": 0.0}
EXPORT_DIR = os.environ.get("EXPORT_DIR") or os.path.join(HERE, "exports")
MAX_VOXELS = float(os.environ.get("FIELD_MAX_VOXELS", "1.5e6"))
MAX_EXPORT_VOXELS = float(os.environ.get("FIELD_MAX_EXPORT_VOXELS", "4e6"))
EXPORT_LOCKED = os.environ.get("EXPORT_LOCKED", "") == "1"


class Superseded(Exception):
    pass


def voxels(P, r):
    return ((round(float(P["W"]) / r) + 1) * (round(float(P["H"]) / r) + 1) *
            (round(float(P["T"]) / r) + 1))


def limit_size(raw, cap):
    """make the voxel size coarser until the block has at most `cap` voxels.
    Returns a note for the status line ('' when nothing changed)."""
    if not cap or cap <= 0:
        return ""
    P = rock_field.complete_params(raw)
    r = float(P["res"])
    if voxels(P, r) <= cap:
        return ""
    r = max(r, (float(P["W"]) * float(P["H"]) * float(P["T"]) / cap) ** (1.0 / 3.0))
    r = math.ceil(r * 1000) / 1000.0
    while voxels(P, r) > cap:
        r += 0.001
    r = round(r, 3)
    note = "res %.3f is too fine for this server: using %.3f in" % (float(P["res"]), r)
    raw["res"] = r
    return note


def with_note(report, note):
    return (note + "\n" + report) if note else report


def clean_cnc(raw):
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, v in raw.items():
        if k in cnc_relief.CNC_DEFAULTS:
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                pass
    return out


def cnc_bytes(res):
    """magic -1, nx, ny, then float32 W, H, then heights and leftover (x-major)"""
    G = res["grid"]
    z = np.ascontiguousarray(np.where(res["cut"] > 0, res["cnc"], np.nan), np.float32)   # NaN = cut out
    left = np.ascontiguousarray(res["leftover"], np.float32)
    return (struct.pack("<iii", -1, G.nx, G.ny) + struct.pack("<ff", G.W, G.H) +
            z.tobytes() + left.tobytes())


def clean_params(raw):
    raw = raw if isinstance(raw, dict) else {}
    return dict((k, v) for k, v in raw.items() if k in rock_field.SPEC)


def stl_bytes(V, F):
    tri = np.concatenate([F[:, [0, 1, 2]], F[:, [0, 2, 3]]], 0)
    p = V[tri].astype(np.float32)                       # (n, 3, 3)
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    rec = np.zeros(len(tri), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n
    rec["v"] = p
    return b"rock field (inches)".ljust(80, b" ") + struct.pack("<I", len(tri)) + rec.tobytes()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Expose-Headers", "X-Info, Content-Disposition")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100000:
            raise ValueError("too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html", "/rockfield.html"):
            with open(os.path.join(HERE, "rockfield.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif path == "/health":
            self._send(200, b"ok")
        elif path == "/params":
            spec = [dict(group=g, name=n, default=d, min=lo, max=hi, dec=dec, desc=desc)
                    for (g, n, d, lo, hi, dec, desc) in rock_field.PARAMS if n != "run"]
            self._send(200, json.dumps(dict(params=spec, version=rock_field.VERSION,
                                            export_locked=EXPORT_LOCKED)).encode(),
                       "application/json")
        elif path == "/progress":
            p = dict(PROG)
            t0 = p.pop("t0")
            p["t"] = round(time.time() - t0, 1) if p["stage"] else 0
            self._send(200, json.dumps(p).encode(), "application/json")
        else:
            self._send(404, b"not found")

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            req = self._body()
        except Exception as e:
            return self._send(400, ("bad request: %s" % e).encode())
        if path == "/generate":
            return self.generate(req)
        if path == "/export":
            return self.export(req)
        self._send(404, b"not found")

    def generate(self, req):
        client = str(req.get("client", ""))[:64]
        raw = clean_params(req.get("params"))
        note = limit_size(raw, MAX_VOXELS)
        with REG:
            COUNTER[0] += 1
            me = COUNTER[0]
            LATEST[client] = me

        def progress(name, i, n):
            # a newer request from the same page: stop at this stage boundary
            # (finished stages stay cached, so nothing is wasted)
            if LATEST.get(client) != me:
                raise Superseded()
            PROG.update(stage=name, i=i, n=n, t0=time.time())

        with LOCK:
            if LATEST.get(client) != me:
                return self._send(204)
            PROG.update(stage="start", i=0, n=7, t0=time.time())
            t0 = time.time()
            try:
                cnc = req.get("cnc") if isinstance(req.get("cnc"), dict) else {}
                if cnc.get("view"):
                    q = clean_cnc(cnc)
                    q["cell"] = 0.05                       # preview spacing
                    res = cnc_relief.run(raw, q, progress=progress, cache=CACHE)
                    PROG.update(stage="")
                    print("%5.1f s  CNC  %s" % (time.time() - t0, res["report"].splitlines()[2]))
                    return self._send(200, cnc_bytes(res), "application/octet-stream",
                                      {"X-Info": urllib.parse.quote(with_note(res["report"], note))})
                out = rock_field.generate(raw, CACHE, progress=progress,
                                          cancel=lambda: LATEST.get(client) != me)
            except (Superseded, rock_field.Cancelled):
                PROG.update(stage="")
                return self._send(204)
            except Exception:
                traceback.print_exc()
                PROG.update(stage="")
                CACHE.clear()
                return self._send(500, traceback.format_exc().encode())
            PROG.update(stage="")
        V = np.ascontiguousarray(out["verts"], np.float32)
        F = np.ascontiguousarray(out["faces"], np.int32)
        body = struct.pack("<ii", len(V), len(F)) + V.tobytes() + F.tobytes()
        print("%5.1f s  %s" % (time.time() - t0, out["report"].splitlines()[-1]))
        self._send(200, body, "application/octet-stream",
                   {"X-Info": urllib.parse.quote(with_note(out["report"], note))})

    def export(self, req):
        raw = clean_params(req.get("params"))
        try:
            raw["res"] = float(req.get("res", raw.get("res", 0.06)))
        except (TypeError, ValueError):
            pass
        note = limit_size(raw, MAX_EXPORT_VOXELS)
        if note:
            print("EXPORT " + note)
        cnc = req.get("cnc") if isinstance(req.get("cnc"), dict) else {}
        if cnc.get("view"):
            return self.export_cnc(raw, clean_cnc(cnc))
        with LOCK:
            PROG.update(stage="export", i=0, n=7, t0=time.time())
            try:
                out = rock_field.generate(raw, EXPORT_CACHE,
                                          progress=lambda n_, i, n: PROG.update(stage="export " + n_, i=i, n=n))
            except Exception:
                traceback.print_exc()
                PROG.update(stage="")
                EXPORT_CACHE.clear()
                return self._send(500, traceback.format_exc().encode())
            finally:
                if MAX_EXPORT_VOXELS > 0:
                    EXPORT_CACHE.clear()       # small server: give the memory back right away
            PROG.update(stage="")
        body = stl_bytes(out["verts"], out["faces"])
        P = out["params"]
        name = "rockfield_%s_seed%d_res%s" % (time.strftime("%Y%m%d-%H%M%S"), P["seed"],
                                               ("%g" % P["res"]).replace(".", "p"))
        try:
            os.makedirs(EXPORT_DIR, exist_ok=True)
            with open(os.path.join(EXPORT_DIR, name + ".stl"), "wb") as f:
                f.write(body)
            with open(os.path.join(EXPORT_DIR, name + ".json"), "w") as f:
                json.dump(dict((k, P[k]) for k in rock_field.SPEC if k != "run"), f, indent=1)
        except Exception:
            traceback.print_exc()
        print("EXPORT %s  (%.1f MB)" % (name, len(body) / 1e6))
        self._send(200, body, "model/stl", {
            "Content-Disposition": 'attachment; filename="%s.stl"' % name,
            "X-Info": urllib.parse.quote(out["report"])})

    def export_cnc(self, raw, q):
        """CNC-safe solid at 0.03 in, plus the 16-bit height map and leftover map"""
        q["cell"] = 0.03
        with LOCK:
            PROG.update(stage="cnc export", i=0, n=2, t0=time.time())
            try:
                res = cnc_relief.run(raw, q, cache=EXPORT_CACHE)
            except Exception:
                traceback.print_exc()
                PROG.update(stage="")
                return self._send(500, traceback.format_exc().encode())
            finally:
                if MAX_EXPORT_VOXELS > 0:
                    EXPORT_CACHE.clear()
            PROG.update(stage="")
        G, P = res["grid"], res["params"]
        V, T, loops = cnc_relief.heightfield_solid(G, res["cnc"], -G.T, res["cut"])
        name = "rockfield_%s_seed%d_cnc%gin" % (time.strftime("%Y%m%d-%H%M%S"), P["seed"], q.get("tool", 0.25))
        body = b""
        try:
            os.makedirs(EXPORT_DIR, exist_ok=True)
            stem = os.path.join(EXPORT_DIR, name)
            cnc_relief.write_stl(stem + ".stl", V, T)
            if res["cutout"] > 0:
                cnc_relief.write_outline(stem, loops, G.W, G.H)
            floor = res["floor"]               # black = floor; cut-out areas black too
            cnc_relief.write_png16(stem + "_height.png", cnc_relief.as_image(
                np.where(res["cut"] > 0, (res["cnc"] - floor) / max(-floor, 1e-6), 0)))
            cnc_relief.write_png16(stem + "_leftover.png", cnc_relief.as_image(res["leftover"] / 0.25))
            with open(stem + ".json", "w") as f:
                json.dump(dict((k, P[k]) for k in rock_field.SPEC if k != "run"), f, indent=1)
            with open(stem + ".txt", "w") as f:
                f.write(res["report"] + "\ncnc: " + json.dumps(res["cnc_params"]) + "\n")
            with open(stem + ".stl", "rb") as f:
                body = f.read()
        except Exception:
            traceback.print_exc()
            return self._send(500, traceback.format_exc().encode())
        print("EXPORT CNC %s  (%.1f MB)" % (name, len(body) / 1e6))
        self._send(200, body, "model/stl", {
            "Content-Disposition": 'attachment; filename="%s.stl"' % name,
            "X-Info": urllib.parse.quote(res["report"])})


def warm_up():
    """solve the default settings once, so the first visitor sees it right away"""
    t = time.time()
    raw = {}
    limit_size(raw, MAX_VOXELS)
    with LOCK:
        try:
            rock_field.generate(raw, CACHE)
        except Exception:
            traceback.print_exc()
            CACHE.clear()
            return
    print("rock field: defaults ready in %.1f s" % (time.time() - t))


if __name__ == "__main__":
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    threading.Thread(target=warm_up, daemon=True).start()
    print("Rock field preview (%s) on http://localhost:%d   (Ctrl+C to stop)%s" % (
        rock_field.VERSION, PORT,
        "   [voxel cap %.1f M, export %.1f M]" % (MAX_VOXELS / 1e6, MAX_EXPORT_VOXELS / 1e6)
        if MAX_VOXELS > 0 else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
