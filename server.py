# -*- coding: utf-8 -*-
"""
Ring server: runs rock_ring.build_ring() and sends the mesh to the web page.

Folder:   seeds/rock/rock_ring.py      (design "rock", unchanged)
          seeds/desert/desert_ring.py  (design "desert", needs numpy)
          server.py       (this file)
          index.html
Run:      python server.py      (or:  pypy server.py  - same file, faster)
          then open http://localhost:8000
          The Cloudflare Tunnel points at this same address.

Rock: standard library only, CPython or PyPy.
Desert: needs numpy. When the server runs on PyPy (no numpy there), Desert
runs in a helper process on regular Python instead (design_worker.py, started
automatically; the server needs "python3" with numpy: apt install python3-numpy).
Rock stays on PyPy and stays fast. If neither works, the Desert tab turns grey
and Rock keeps working.

STL export lock: when the environment variable EXPORT_KEY is set, /export
needs the header X-Export-Key with the same value (the page sends it when
opened with ?studio=<key>). Unset = open (fine on your own computer).

Endpoints
  GET  /           index.html
  GET  /params?design=rock|desert
                   the five controls, the seed names and the ring size range
                   of that design, plus the list of designs
  POST /generate   JSON {"client": "...", "design": "rock",
                         "params": {"form": 50, ..., "cuts_seed": 2, "ring_size": 8.5}}
                   -> binary mesh, one of two layouts:
                      grid    (rock):   int32 nt, int32 M, int32 flags, float32 xyz * nt*M,
                                        then (flags & 2) 1 bit per quad: split a-c (0) or b-d (1)
                      indexed (desert): int32 -2, int32 nv, int32 nq,
                                        float32 xyz * nv, uint32 quad * nq
                   header X-Info = the script's info JSON (url-encoded)
                   The mesh is a fixed nt x M quad grid, so the page builds the
                   faces itself and only the positions travel over the network.
  POST /export     same body -> binary STL (mm) at production quality (0.12 mm).
                   A copy plus its info JSON is saved in the exports folder.

Rock field (a separate app in projects/rock_field/: rock_field.py, cnc_relief.py,
rockfield_server.py, rockfield.html): server.py starts rockfield_server.py
on regular Python (python3 with numpy, like the
Desert helper) on 127.0.0.1:8010 and passes everything under /rockfield/
through to it, so it shares this site's address:
    https://<site>/rockfield/              the rock field page
    https://<site>/rockfield/?studio=<key> same, with STL export
It restarts by itself if it stops. FIELD_PORT changes its port; FIELD=0 turns
it off.
"""

import array
import hmac
import http.client
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import glob  # noqa: E402
for _d in sorted(glob.glob(os.path.join(HERE, "seeds", "*", ""))):   # every seed folder is importable
    sys.path.insert(0, _d)
import rock_ring  # noqa: E402

class WorkerDesign(object):
    """A design whose script needs numpy, run by regular Python in a helper
    process (design_worker.py) while this server stays on PyPy. It offers the
    same names the server uses from a ring module (CONTROLS, SEEDS, RING_SIZE,
    VERSION, map_controls) plus build(), which returns the finished bytes."""

    def __init__(self, module, python):
        self.module, self.python = module, python
        self.lock = threading.Lock()
        self.proc, spec = self._spawn()
        self.CONTROLS = tuple(spec["controls"])
        self.SEEDS = tuple(spec["seeds"])
        self.RING_SIZE = spec["ring_size"]
        self.VERSION = spec["version"]

    def _spawn(self):
        p = subprocess.Popen([self.python, "-u", os.path.join(HERE, "design_worker.py"), self.module],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=HERE)
        head, _ = self._read(p)
        if not head.get("ok"):
            p.kill()
            raise RuntimeError(head.get("error") or "helper failed to start")
        return p, head["spec"]

    @staticmethod
    def _read(p):
        line = p.stdout.readline()
        if not line:
            raise RuntimeError("design helper stopped")
        head = json.loads(line)
        n = int(head.get("len") or 0)
        body = p.stdout.read(n) if n else b""
        return head, body

    @staticmethod
    def _send(p, req):
        p.stdin.write(json.dumps(req).encode("utf-8") + b"\n")
        p.stdin.flush()

    def call(self, req, fresh=False):
        """fresh=True runs the request in a one-off helper (big STL exports),
        so its memory goes back to the system as soon as it is done"""
        with self.lock:
            if fresh:
                p, _ = self._spawn()
                try:
                    self._send(p, req)
                    return self._read(p)
                finally:
                    try:
                        p.stdin.close()
                        p.wait(timeout=30)
                    except Exception:
                        p.kill()
            for attempt in (0, 1):            # restart a helper that crashed, once
                try:
                    if self.proc is None or self.proc.poll() is not None:
                        self.proc, _ = self._spawn()
                    self._send(self.proc, req)
                    return self._read(self.proc)
                except (OSError, RuntimeError, ValueError):
                    if self.proc is not None:
                        self.proc.kill()
                    self.proc = None
                    if attempt:
                        raise

    def map_controls(self, **args):
        head, _ = self.call({"cmd": "map", "args": args})
        if not head.get("ok"):
            raise ValueError(head.get("error"))
        return None, head["used"]

    def build(self, args, kind):
        return self.call({"cmd": "build", "args": args, "kind": kind,
                          "cache": "live" if kind == "mesh" else "export"}, fresh=(kind == "stl"))


# ---- designs: name -> module with the rock_ring API
DESIGNS = {"rock": rock_ring}
DESIGN_ORDER = ["rock", "desert"]
DESIGN_LABEL = {"rock": "Rock", "desert": "Desert"}
DESIGN_ERR = {}
# regular Python with numpy (+ manifold3d): on PyPy use "python3"; on regular
# Python use this same interpreter (on Windows "python3" can be a different one)
DESIGN_PYTHON = os.environ.get("DESIGN_PYTHON") or ("python3" if sys.implementation.name == "pypy" else sys.executable)
try:
    import desert_ring  # noqa: E402
    DESIGNS["desert"] = desert_ring
except Exception as _e:   # e.g. no numpy under PyPy: run it in a helper process instead
    try:
        DESIGNS["desert"] = WorkerDesign("desert_ring", DESIGN_PYTHON)
    except Exception as _e2:
        DESIGN_ERR["desert"] = "%s: %s (helper with %s: %s)" % (type(_e).__name__, _e, DESIGN_PYTHON, _e2)


class CutHelper(object):
    """cut_worker.py in a helper process (regular Python + manifold3d): subtracts
    Rock's chisel cuts as real 3D booleans. If it can't start, Rock falls back to
    the old slice-by-slice cuts (rock_ring.CUT_MODE = "grid")."""

    def __init__(self, python):
        self.python = python
        self.lock = threading.Lock()
        self.proc = None
        self.bodies = []            # body keys the helper holds (newest last)
        self._spawn()

    def _spawn(self):
        p = subprocess.Popen([self.python, "-u", os.path.join(HERE, "seeds", "rock", "cut_worker.py")],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=HERE)
        head, _ = WorkerDesign._read(p)
        if not head.get("ok"):
            p.kill()
            raise RuntimeError(head.get("error") or "cut helper failed to start")
        self.proc, self.bodies = p, []

    def cut(self, out, kind, body_key):
        """the grid ring + its cut plan -> (bytes, volume mm3, triangles)"""
        with self.lock:
            for attempt in (0, 1):
                try:
                    if self.proc is None or self.proc.poll() is not None:
                        self._spawn()
                    send_body = body_key not in self.bodies
                    req = {"cmd": "cut", "kind": kind, "body_key": body_key, "cutters": out["cutters"]}
                    payload = b""
                    if send_body:
                        payload = cut_payload(out)
                        req.update(nv=len(out["verts"]), nf=2 * len(out["faces"]),
                                   core_nt=out["core"]["nt"], core_mc=out["core"]["mc"])
                    req["len"] = len(payload)
                    self.proc.stdin.write(json.dumps(req).encode("utf-8") + b"\n" + payload)
                    self.proc.stdin.flush()
                    head, data = WorkerDesign._read(self.proc)
                    if head.get("error") == "need_body":
                        self.bodies = []
                        continue
                    if not head.get("ok"):
                        raise RuntimeError(head.get("error"))
                    if send_body:
                        self.bodies = (self.bodies + [body_key])[-2:]
                    return data, head["volume"], head["tris"]
                except (OSError, ValueError):
                    if self.proc is not None:
                        self.proc.kill()
                    self.proc = None
                    if attempt:
                        raise
            raise RuntimeError("cut helper lost the body twice")


def cut_payload(out):
    """grid ring as triangles (same diagonals as the page) + the core tube"""
    tris = array.array("I")
    sp = out.get("split") or [0] * len(out["faces"])
    for (a, b, c, d), s_ in zip(out["faces"], sp):
        if s_:
            tris.extend((a, b, d, b, c, d))
        else:
            tris.extend((a, b, c, a, c, d))
    pos = array.array("f", [c for v in out["verts"] for c in v])
    core = array.array("f", [c for v in out["core"]["verts"] for c in v])
    if sys.byteorder != "little":
        for a_ in (tris, pos, core):
            a_.byteswap()
    return pos.tobytes() + tris.tobytes() + core.tobytes()


CUTS = None
if getattr(rock_ring, "CUT_MODE", "grid") == "boolean":
    try:
        CUTS = CutHelper(DESIGN_PYTHON)
    except Exception as _e:
        print("cut helper off (%s): Rock uses the old grid cuts" % _e)
        rock_ring.CUT_MODE = "grid"


def design_of(name):
    name = str(name or "rock").lower()
    if name in DESIGNS:
        return name, DESIGNS[name]
    if name in DESIGN_ERR:
        raise ValueError("design '%s' is not available on this server: %s" % (name, DESIGN_ERR[name]))
    raise ValueError("unknown design '%s'" % name)


def allowed(mod):
    return set(mod.CONTROLS) | set(mod.SEEDS) | {"ring_size"}


SLIDES_HOST = "slides.ring"   # Host header sent by the slides tunnel (setup.sh, ring-slides-tunnel)
PLAN_HOST = "plan.ring"       # Host header sent by the business plan tunnel (setup.sh, ring-plan-tunnel)
HOST = os.environ.get("HOST", "127.0.0.1")   # local only; the tunnel connects here
PORT = int(os.environ.get("PORT", "8000"))
EXPORT_KEY = os.environ.get("EXPORT_KEY", "")   # see the note at the top
# mesh quality (fixed, not a customer control): 0 preview 0.32 mm, 1 standard 0.20 mm.
# PyPy solves quality 1 in ~0.2 s, faster than CPython does quality 0, so use it there.
QUALITY = {
    # with boolean cuts the grid only carries the soft rock body (cut edges are
    # exact at any grid size), so the coarse grid is enough and much faster
    "rock": 0 if getattr(rock_ring, "CUT_MODE", "grid") == "boolean" or sys.implementation.name != "pypy" else 1,
    "desert": 0,          # 0.17 mm voxels, ~1-2 s per change (numpy)
}

LOCK = threading.Lock()   # build_ring() and its caches are single-threaded
REG = threading.Lock()    # guards LATEST / COUNTER (never held during a solve)
STAGES = {}               # stage caches, one per design
RESULTS = rock_ring._LRU(32)   # finished meshes: moving a slider back is instant
LATEST = {}               # browser id -> newest request number
COUNTER = [0]


class FieldApp(object):
    """rockfield_server.py in its own process (regular Python + numpy).
    The ring site passes /rockfield/... through to it (see Handler.field_proxy)."""

    PREFIX = "/rockfield"

    def __init__(self, python, port):
        self.python, self.port = python, port
        self.script = os.path.join(HERE, "projects", "rock_field", "rockfield_server.py")
        self.proc = None
        self.lock = threading.Lock()
        self.error = ""

    def start(self):
        """start (or restart) the helper if it is not running"""
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                return
            if not os.path.exists(self.script):
                self.error = "rockfield_server.py not found"
                return
            env = dict(os.environ, PORT=str(self.port), HOST="127.0.0.1",
                       EXPORT_LOCKED="1" if EXPORT_KEY else "0",
                       EXPORT_DIR=os.path.join(EXPORT_DIR, "rockfield"))
            env.pop("EXPORT_KEY", None)          # the helper never needs the key itself
            try:
                self.proc = subprocess.Popen([self.python, "-u", self.script],
                                             cwd=os.path.dirname(self.script), env=env)
                self.error = ""
            except OSError as e:
                self.proc = None
                self.error = "could not start %s: %s" % (self.python, e)

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def request(self, method, path, body, headers):
        """one request to the helper -> open HTTPResponse (caller reads it)"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=900)
        conn.request(method, path, body=body, headers=headers)
        return conn, conn.getresponse()


FIELD = None
if os.environ.get("FIELD", "1") != "0":
    FIELD = FieldApp(DESIGN_PYTHON, int(os.environ.get("FIELD_PORT", "8010")))


EXPORT_QUALITY = 2        # production resolution (rock 0.12 mm, desert 0.08 mm voxels)
EXPORT_STAGES = {}        # separate caches, so exports don't evict the live view's stages
EXPORT_DIR = os.path.join(HERE, "exports")


def build_body(mod, args, stages, kind):
    """build one ring -> (bytes or None, info, number of faces).
    kind "mesh" = the page's preview format, "stl" = production STL."""
    if isinstance(mod, WorkerDesign):
        head, body = mod.build(args, kind)
        if not head.get("ok"):
            return None, head.get("info") or {"ok": False, "error": head.get("error")}, 0
        return body, head["info"], int(head.get("faces") or 0)
    out, info = mod.build_ring(cache=stages, **args)
    if out is None:
        return None, info, 0
    if out.get("cutters") is not None and CUTS is not None:
        # Rock with boolean cuts: the helper subtracts them (exact flat faces)
        P = out["params"]
        body_key = "%s|%s" % (id(stages), "|".join("%s=%s" % (k, v) for k, v in sorted(args.items())
                                                   if not k.startswith("cuts")))
        body, vol, ntris = CUTS.cut(out, "stl" if kind == "stl" else "mesh", body_key)
        cm3 = vol / 1000.0
        info["weight_g"] = {"silver925": round(cm3 * rock_ring.DENS_SILVER, 2),
                            "gold14k": round(cm3 * rock_ring.DENS_14K, 2),
                            "gold18k": round(cm3 * rock_ring.DENS_18K, 2)}
        info["cuts"] = "boolean"
        info.pop("resolved", None)
        return body, info, ntris // 2
    if kind == "mesh":
        body = mesh_bytes(out)
    else:
        body = stl_bytes(out) if is_grid(out) else mod.stl_bytes(out)
    info.pop("resolved", None)
    return body, info, len(out["faces"])


def is_grid(out):
    return "nt" in out and "M" in out


def stl_bytes(out):
    """binary STL in mm, triangles wound outward"""
    verts, faces = out["verts"], out["faces"]
    flip = is_flipped(out)
    buf = bytearray()
    buf += b"rock ring".ljust(80, b" ")
    buf += struct.pack("<I", 2 * len(faces))
    pack = struct.Struct("<12fH").pack
    sp = out.get("split") or [0] * len(faces)
    for (a, b, c, d), s_ in zip(faces, sp):
        for tri in (((a, b, d), (b, c, d)) if s_ else ((a, b, c), (a, c, d))):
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
    sp = out.get("split")
    # flags: bit 0 = faces wind inward, bit 1 = a split bitmask follows the positions
    head = array.array("i", [nt, M, (1 if is_flipped(out) else 0) | (2 if sp else 0)])
    pos = array.array("f", [c for v in verts for c in v])
    if sys.byteorder != "little":
        head.byteswap()
        pos.byteswap()
    body = head.tobytes() + pos.tobytes()
    if sp:
        # one bit per quad (0 = split a-c, 1 = split b-d), packed 8 per byte
        bits = bytearray((len(sp) + 7) // 8)
        for q, v in enumerate(sp):
            if v:
                bits[q >> 3] |= 1 << (q & 7)
        body += bytes(bits)
    return body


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

    def is_field(self):
        p = self.path.split("?")[0]
        return FIELD is not None and (p == FieldApp.PREFIX or p.startswith(FieldApp.PREFIX + "/"))

    def field_proxy(self, method):
        """pass /rockfield/... through to the rock field helper"""
        path, _, query = self.path.partition("?")
        if path == FieldApp.PREFIX:            # /rockfield -> /rockfield/ so the page's relative links work
            return self._send(301, b"", extra={"Location": FieldApp.PREFIX + "/" + ("?" + query if query else "")})
        sub = path[len(FieldApp.PREFIX):] or "/"
        if method == "POST" and sub == "/export" and EXPORT_KEY and not hmac.compare_digest(
                (self.headers.get("X-Export-Key") or "").encode("utf-8"), EXPORT_KEY.encode("utf-8")):
            return self._send(403, b"export key required")
        body = None
        if method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > 100000:
                return self._send(413, b"too large")
            body = self.rfile.read(n)
        headers = {"Content-Type": self.headers.get("Content-Type") or "application/json"}
        resp = None
        for attempt in range(25):              # helper starting up: wait up to ~12 s
            try:
                conn, resp = FIELD.request(method, sub + ("?" + query if query else ""), body, headers)
                break
            except (ConnectionError, OSError):
                FIELD.start()
                if not FIELD.running() and FIELD.error:
                    break
                time.sleep(0.5)
        if resp is None:
            msg = "The rock field app is not running%s. Try again in a few seconds." % (
                ": " + FIELD.error if FIELD.error else "")
            return self._send(503, msg.encode("utf-8"))
        try:
            self.send_response(resp.status)
            self.send_header("Access-Control-Expose-Headers", "X-Info, Content-Disposition")
            self.send_header("Cache-Control", "no-store")
            for k in ("Content-Type", "Content-Length", "X-Info", "Content-Disposition"):
                v = resp.getheader(k)
                if v is not None:
                    self.send_header(k, v)
            self.end_headers()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass                               # the visitor closed the page
        finally:
            conn.close()

    def do_GET(self):
        if self.is_field():
            return self.field_proxy("GET")
        path = self.path.split("?")[0]
        # the second tunnel (ring-slides-tunnel) sends Host: slides.ring, so its bare address opens
        # the deck; /?demo=1 and everything else still work there for the deck's live phone
        host = (self.headers.get("Host") or "").split(":")[0]
        if self.path == "/" and host == SLIDES_HOST:
            return self._send(302, b"", extra={"Location": "/slides/deck.html"})
        if self.path == "/" and host == PLAN_HOST:     # third tunnel: the full business plan slideshow
            return self._send(302, b"", extra={"Location": "/slides/business_plan.html"})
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
        elif path == "/present" or path.startswith("/present/"):
            self.present(path)
        elif path == "/slides" or path.startswith("/slides/"):
            self.slides(path)
        else:
            self._send(404, b"not found")

    # /present/ : slide decks for talks (files in present/, flat, no subfolders). The decks
    # embed the live configurator as an iframe of /?demo=1 on the same address.
    PRESENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                     ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
                     ".webp": "image/webp", ".webm": "video/webm", ".mp4": "video/mp4", ".pdf": "application/pdf"}

    def present(self, path):
        if path in ("/present", "/present/"):
            return self._send(302, b"", extra={"Location": "/present/index.html"})
        name = urllib.parse.unquote(path[len("/present/"):])
        ext = os.path.splitext(name)[1].lower()
        f = os.path.join(HERE, "present", name)
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or ext not in self.PRESENT_TYPES
                or not os.path.isfile(f)):
            return self._send(404, b"not found")
        with open(f, "rb") as fh:
            self._send(200, fh.read(), self.PRESENT_TYPES[ext])

    # /slides/ : the presentation deck (slides/deck.html) and its files, subfolders allowed.
    # slides/source/ is private (business plan) and never served.
    def slides(self, path):
        if path in ("/slides", "/slides/"):
            return self._send(302, b"", extra={"Location": "/slides/deck.html"})
        name = urllib.parse.unquote(path[len("/slides/"):])
        parts = name.split("/")
        ext = os.path.splitext(name)[1].lower()
        f = os.path.join(HERE, "slides", *parts)
        if (not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", x) for x in parts) or parts[0] == "source"
                or ext not in self.PRESENT_TYPES or not os.path.isfile(f)):
            return self._send(404, b"not found")
        with open(f, "rb") as fh:
            self._send(200, fh.read(), self.PRESENT_TYPES[ext])

    def do_POST(self):
        if self.is_field():
            return self.field_proxy("POST")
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
                    body, info, _nf = build_body(mod, args, stages, "mesh")
                    if body is None:
                        print("build_ring error: %s" % info.get("error"))
                        stages.clear()
                        return self._send(500, json.dumps(info).encode("utf-8"), "application/json")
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
        if EXPORT_KEY and not hmac.compare_digest(
                (self.headers.get("X-Export-Key") or "").encode("utf-8"), EXPORT_KEY.encode("utf-8")):
            return self._send(403, b"export key required")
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
                body, info, nfaces = build_body(mod, args, stages, "stl")
                if body is None:
                    stages.clear()
                    return self._send(500, json.dumps(info).encode("utf-8"), "application/json")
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
            ms, name, 2 * nfaces, len(body) / 1e6))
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
        build_body(DESIGNS["desert"], {"quality": QUALITY["desert"]}, STAGES.setdefault("desert", {}), "mesh")
    print("warmed up in %.1f s" % (time.time() - t))


if __name__ == "__main__":
    if FIELD is not None:
        FIELD.start()      # starts now, warms up while the ring designs do
    warm_up()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    impl = sys.implementation.name
    print("Ring server (%s, %s) on http://localhost:%d   (Ctrl+C to stop)%s" % (
        impl, ", ".join(m.VERSION for m in DESIGNS.values()), PORT,
        "   [STL export locked]" if EXPORT_KEY else ""))
    for n_, m_ in DESIGNS.items():
        if isinstance(m_, WorkerDesign):
            print("  design '%s' runs in a helper process (%s)" % (n_, m_.python))
    for n_, e_ in DESIGN_ERR.items():
        print("  design '%s' is off: %s" % (n_, e_))
    if FIELD is not None:
        print("  rock field: /rockfield/ -> %s on port %d%s" % (
            FIELD.python, FIELD.port, "" if FIELD.running() else "  (NOT running: %s)" % FIELD.error))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if FIELD is not None and FIELD.running():
            FIELD.proc.terminate()     # don't leave the helper holding its port
