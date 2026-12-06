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


# ---- finishing the cut surfaces (real geometry, so it is in the STL too) ----
REFINE_MM = 0.3       # cut faces are split into triangles about this size (texture and shading need it)
EDGE_SOFT = 2         # smoothing passes on cut edges only: a slight round-over, not a razor edge
WAVE_MM = 0.03        # faint unevenness of a hand-driven chisel on the cut faces (0 = machine flat)
WAVE_LEN = 0.9        # mm, size of that unevenness


def _smooth_noise(P):
    """smooth 3D noise vector field (sum of random sine waves), deterministic"""
    rng = np.random.default_rng(7)
    out = np.zeros_like(P)
    for octave, amp in ((1.0, 1.0), (2.1, 0.45)):
        for c in range(3):
            dirs = rng.normal(size=(4, 3))
            dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
            ph = rng.uniform(0, 2 * np.pi, 4)
            out[:, c] += amp * np.sin(P @ dirs.T * (2 * np.pi * octave / WAVE_LEN) + ph).sum(1) / 2.0
    return out


def finish(M, ring_id):
    """M -> (V, T): refine the cut faces, soften cut edges slightly, add chisel waviness.
    Only vertices on cut faces (and the rim where they meet the ring) move."""
    M = M.refine_to_length(REFINE_MM)
    m = M.to_mesh()
    V = np.array(m.vert_properties[:, :3], np.float64)
    T = np.asarray(m.tri_verts, np.int64)
    run_idx = np.asarray(m.run_index, np.int64) // 3
    run_id = np.asarray(m.run_original_id)
    cut_tri = np.zeros(len(T), bool)
    for r in range(len(run_id)):
        if run_id[r] != ring_id:
            cut_tri[run_idx[r]:run_idx[r + 1]] = True
    if not cut_tri.any():
        return V.astype("<f4"), T.astype("<u4")
    cutv = np.zeros(len(V), bool)
    cutv[T[cut_tri].ravel()] = True
    E = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    E = np.concatenate([E, E[:, ::-1]])
    act = cutv.copy()
    act[E[cutv[E[:, 0]], 1]] = True                    # plus the ring vertices touching a cut
    deg = np.bincount(E[:, 0], minlength=len(V)).astype(np.float64)[:, None]
    w = act[:, None].astype(np.float64)
    for _ in range(EDGE_SOFT):
        for lam in (0.5, -0.53):                        # Taubin: rounds edges without shrinking
            nb = V[E[:, 1]]                             # sum of neighbours (bincount is ~10x add.at)
            avg = np.stack([np.bincount(E[:, 0], nb[:, c], len(V)) for c in range(3)], 1)
            V = V + lam * w * (avg / np.maximum(deg, 1) - V)
    if WAVE_MM > 0:
        V[cutv] += WAVE_MM * _smooth_noise(V[cutv])
    return V.astype("<f4"), T.astype("<u4")


def mesh_bytes(V, T):
    return struct.pack("<iii", -3, len(V), len(T)) + V.tobytes() + T.tobytes(), len(T)


def stl_bytes(V, T):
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
        ring = solid(V, F).as_original()        # tag its faces, to tell them from cut faces later
        bodies = (ring, core)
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
    V, T = finish(M, bodies[0].original_id())
    out, n = (stl_bytes if req.get("kind") == "stl" else mesh_bytes)(V, T)
    P_ = V[T].astype(np.float64)                        # volume after finishing (for the weight)
    vol = float(np.einsum("ij,ij->i", P_[:, 0], np.cross(P_[:, 1], P_[:, 2])).sum() / 6.0)
    return {"ok": True, "volume": abs(vol), "tris": n}, out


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
