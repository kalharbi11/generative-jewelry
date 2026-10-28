# -*- coding: utf-8 -*-
"""
Cut helper for Rock: subtracts the chisel cuts from the ring as real 3D
booleans (manifold3d), so cut faces are exactly flat and their edges exactly
straight at any angle. Runs on regular Python (numpy + manifold3d) for
server.py, which stays on PyPy. server.py starts it automatically.

    python3 cut_worker.py

Protocol on stdin / stdout (one request at a time):
  request : one JSON line {"cmd": "cut", "nv", "nf", "core_nt", "core_mc",
            "cutters": {"wedges": [{"planes": [[nx, ny, nz, o], ...], "cap": [..], "center": [x, y, z],
                                    "reach": r}], "hulls": [[a, b], ...]},
            "kind": "mesh" | "stl", "len": N}  followed by N bytes:
            float32 xyz * nv, uint32 tri * nf, float32 xyz * core_nt*core_mc
  reply   : one JSON line {"ok": true, "volume": mm3, "tris": n, "ms": t, "len": N}
            followed by N bytes: mesh  = int32 -3, nv, nt, float32 xyz * nv, uint32 tri * nt
                                 stl   = binary STL
The first reply (on start) is {"ok": true, "version": ...}.
"""
import json
import struct
import sys
import time
import traceback

import numpy as np
import manifold3d as m3

PIPE_OUT = sys.stdout.buffer
sys.stdout = sys.stderr


def reply(head, body=b""):
    head["len"] = len(body)
    PIPE_OUT.write(json.dumps(head).encode("utf-8") + b"\n")
    if body:
        PIPE_OUT.write(body)
    PIPE_OUT.flush()


def solid(V, F):
    """Manifold from a closed triangle mesh, whichever way its faces wind"""
    V = np.array(V, np.float32, order="C", copy=True)     # writable copies (read-only views are refused)
    F = np.array(F, np.uint32, order="C", copy=True)
    M = m3.Manifold(m3.Mesh(vert_properties=V, tri_verts=F))
    if M.volume() < 0 or M.status() != m3.Error.NoError:
        M = m3.Manifold(m3.Mesh(vert_properties=V, tri_verts=np.ascontiguousarray(F[:, ::-1])))
    return M


def grid_tris(nt, mc):
    """faces of a closed nt x mc grid tube (the core)"""
    i = np.arange(nt)[:, None]
    j = np.arange(mc)[None, :]
    a = i * mc + j
    b = i * mc + (j + 1) % mc
    c = ((i + 1) % nt) * mc + (j + 1) % mc
    d = ((i + 1) % nt) * mc + j
    return np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3),
                           np.stack([a, c, d], -1).reshape(-1, 3)]).astype(np.uint32)


def wedge(cut, capped=False):
    """one cut: a cube around it, trimmed to the intersection of its planes"""
    r = cut["reach"]
    w = m3.Manifold.cube((2 * r, 2 * r, 2 * r), True).translate(tuple(cut["center"]))
    for nx, ny, nz, o in cut["planes"] + ([cut["cap"]] if capped else []):
        w = w.trim_by_plane((-nx, -ny, -nz), -o)            # keep n.x <= o
    return w


BODIES = {}      # body_key -> (ring solid, core solid): moving only the Cuts slider reuses them
BODY_KEEP = 2


def apply_cuts(ring, core, plan):
    """plan: {"wedges": [...], "hulls": [[a, b], ...]}. Cuts that almost touch
    are joined by the hull of the two (capped near the surface), so no thin
    fin of metal stays between them."""
    if not plan or not plan.get("wedges"):
        return ring
    ws = plan["wedges"]
    parts = [wedge(c) for c in ws]
    for a, b in plan.get("hulls") or []:
        parts.append(m3.Manifold.batch_hull([wedge(ws[a], True), wedge(ws[b], True)]))
    cut = m3.Manifold.batch_boolean(parts, m3.OpType.Add)
    if core is not None:
        cut = cut - core                                  # the core is never cut
    return ring - cut


def mesh_bytes(M):
    m = M.to_mesh()
    V = np.ascontiguousarray(np.asarray(m.vert_properties)[:, :3], "<f4")
    T = np.ascontiguousarray(np.asarray(m.tri_verts), "<u4")
    return struct.pack("<iii", -3, len(V), len(T)) + V.tobytes() + T.tobytes(), len(T)


def stl_bytes(M):
    m = M.to_mesh()
    V = np.asarray(m.vert_properties)[:, :3].astype("<f4")
    T = np.asarray(m.tri_verts)
    P = V[T]                                             # (n, 3, 3)
    N = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = N, P
    return b"rock ring".ljust(80, b" ") + struct.pack("<I", len(T)) + rec.tobytes(), len(T)


def handle(req, body):
    key = req.get("body_key")
    if body:
        nv, nf = req["nv"], req["nf"]
        cnt, cmc = req.get("core_nt", 0), req.get("core_mc", 0)
        o = 0
        V = np.frombuffer(body, "<f4", nv * 3, o).reshape(nv, 3)
        o += nv * 12
        F = np.frombuffer(body, "<u4", nf * 3, o).reshape(nf, 3)
        o += nf * 12
        core = solid(np.frombuffer(body, "<f4", cnt * cmc * 3, o).reshape(-1, 3),
                     grid_tris(cnt, cmc)) if cnt else None
        bodies = (solid(V, F), core)
        if key:
            BODIES.pop(key, None)
            BODIES[key] = bodies
            while len(BODIES) > BODY_KEEP:
                BODIES.pop(next(iter(BODIES)))
    elif key in BODIES:
        bodies = BODIES[key]
    else:
        return {"ok": False, "error": "need_body"}, b""
    M = apply_cuts(bodies[0], bodies[1], req.get("cutters"))
    out, n = (stl_bytes if req.get("kind") == "stl" else mesh_bytes)(M)
    return {"ok": True, "volume": M.volume(), "tris": n}, out


def main():
    reply({"ok": True, "version": "cut_worker 1.0"})
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            body = sys.stdin.buffer.read(req["len"]) if req.get("len") else b""
            t = time.time()
            head, out = handle(req, body)
            head["ms"] = int((time.time() - t) * 1000)
            reply(head, out)
        except Exception as e:
            traceback.print_exc()
            reply({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})


if __name__ == "__main__":
    main()
