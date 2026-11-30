# -*- coding: utf-8 -*-
"""
CNC RELIEF  -  makes a rock_field design machinable on a 3-axis router
=======================================================================
numpy only (same as rock_field.py, which must sit in the same folder).

    python cnc_relief.py exports/rockfield_..._seed677_res0p06.json
    python cnc_relief.py settings.json tool=0.25 cell=0.03 clearance=0.02
    python cnc_relief.py "{\"seed\": 677, ...}"            (Copy settings text)

Writes next to the settings file (or into ./cnc):
    <name>_cnc.stl        closed solid in inches, top face at z = 0
    <name>_cnc.png        16-bit height map (white = top, black = floor),
                          for CAM programs that import images (VCarve, Aspire)
    <name>_leftover.png   where the bit cannot follow the design
                          (black = exact, white = 0.25 in or more left on)
    <name>_cnc.txt        report
    <name>_outline.dxf/.svg   the cut-out outline (only when cutOut removes foam)

WHAT IT DOES
  1 DESIGN    the surface as one height per (x, y), seen from above.
              Terrain + melt only (strata, flutes, caves, honeycomb and sag
              all at 0): computed exactly at the CNC resolution.
              Anything 3D switched on: built as a voxel field and the
              highest foam point of every column is kept, which removes
              every undercut (a 3-axis bit only sees the top).
  2 FLOOR     never below the back plate (T - base deep).
  3 BIT       rolls a ball-nose (or flat end mill) of the given diameter
              over the surface: the result is exactly what the bit can
              cut. Any valley, pit or crease narrower than the bit is
              filled to the height where the bit touches both sides.
              'clearance' adds a little to the bit size for safety.
  4 HOLDER    optional: with fluteLen > 0, narrow pits deeper than the
              flute length are also limited by the holder / collet.
  5 RIDGES    optional: with minRidge > 0, peaks thinner than that are
              blunted so thin foam fins don't snap off.
"""

import json
import math
import os
import struct
import sys
import time
import zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rock_field as rf  # noqa: E402

VERSION = "cnc_relief 0.3"

# (name, default, description)
CNC_PARAMS = [
    ("tool", 0.25, "bit diameter (in)"),
    ("ball", 1, "1 ball-nose, 0 flat end mill"),
    ("clearance", 0.02, "added to the bit diameter for the valley check (in)"),
    ("cell", 0.03, "grid spacing of the CNC surface (in). 0.03 export, 0.05 preview"),
    ("fluteLen", 0.0, "cutting length of the bit (in); 0 = ignore the holder"),
    ("holderDia", 0.75, "diameter of the collet / holder above the flutes (in)"),
    ("minRidge", 0.0, "blunt peaks thinner than this (in); 0 = off"),
]
CNC_DEFAULTS = dict((n, d) for (n, d, _) in CNC_PARAMS)

LAYERS_3D = ("strDepth", "fluDepth", "cavAmt", "hcAmt", "sagLen")


def is_heightfield(P):
    """True when the design has no 3D layers: then it is exactly terrain + melt"""
    return (P["strDepth"] <= 0 and P["fluDepth"] <= 0 and P["sagLen"] <= 0 and
            (P["cavAmt"] <= 0 or P["cavLevels"] <= 0) and
            (P["hcAmt"] <= 0 or P["hcLevels"] <= 0))


# --------------------------------------------------------------------------
# 1  design height map
# --------------------------------------------------------------------------
class _G2(object):
    """the parts of rock_field.Grid the terrain stage needs, at any xy spacing"""

    def __init__(self, P, cell):
        self.W, self.H, self.T = float(P["W"]), float(P["H"]), float(P["T"])
        self.nx = int(round(self.W / cell)) + 1
        self.ny = int(round(self.H / cell)) + 1
        self.x = np.linspace(0, self.W, self.nx).astype(np.float32)
        self.y = np.linspace(0, self.H, self.ny).astype(np.float32)
        self.dx = self.W / (self.nx - 1)
        self.dy = self.H / (self.ny - 1)
        self.res = cell
        self.wall = bool(P["wall"])
        self.up = 1 if self.wall else 2


def design_heights(P, cell, cache=None):
    """height of the design surface on a (nx, ny) grid, z = 0 top.
    Returns (G2, h, undercut_share, cut); cut > 0 where foam is kept."""
    G = _G2(P, cell)
    floor = -G.T + P["base"]
    Hf, _zone, cut = rf.stage_terrain(P, G)        # outline always from the smooth terrain
    if is_heightfield(P):
        # exact: rho = H(x,y) - z blurred in 3D is H blurred in x,y
        m = max(P["melt"], 0.6 * P["res"])
        h = rf.ndi.gaussian_filter(Hf, (m / G.dx, m / G.dy))
        return G, np.clip(h, floor, 0.0).astype(np.float32), 0.0, cut
    # 3D design: voxel field, then the top of every column
    out = rf.generate(P, cache)
    rho, V = out["rho"], out["grid"]
    ins = rho > 0
    k = V.nz - 1 - np.argmax(ins[:, :, ::-1], axis=2)          # highest foam voxel
    has = ins.any(axis=2)
    I, J = np.indices(k.shape)
    r0 = rho[I, J, k]
    k1 = np.minimum(k + 1, V.nz - 1)
    r1 = np.where(k1 > k, rho[I, J, k1], -1.0)
    t = np.clip(r0 / np.maximum(r0 - r1, 1e-9), 0, 1)
    top = np.where(has, V.z[k] + t * V.dz * (k1 > k), floor)
    filled = np.maximum.accumulate(ins[:, :, ::-1], axis=2)[:, :, ::-1]
    under = float((filled & ~ins).any(axis=2).mean())
    # resample the voxel-spaced top onto the CNC grid
    xi = (G.x / V.dx)[:, None] + 0 * G.y[None, :]
    yi = (G.y / V.dy)[None, :] + 0 * G.x[:, None]
    h = rf.ndi.map_coordinates(top, [xi, yi], order=1)
    return G, np.clip(h, floor, 0.0).astype(np.float32), under, cut


# --------------------------------------------------------------------------
# 2  rolling the bit: grey-scale dilation / erosion with the tool shape
# --------------------------------------------------------------------------
def _kernel(radius, cell, ball):
    R = int(math.ceil(radius / cell))
    offs = []
    for di in range(-R, R + 1):
        for dj in range(-R, R + 1):
            d = cell * math.hypot(di, dj)
            if d <= radius + 1e-9:
                add = math.sqrt(max(radius * radius - d * d, 0.0)) if ball else radius
                offs.append((di, dj, np.float32(add)))
    return R, offs


def _dilate(a, R, offs, fill):
    """out[p] = max over offsets of a[p+o] + add   (a padded by R with fill)"""
    p = np.pad(a, R, mode="constant", constant_values=fill)
    n0, n1 = a.shape
    out = np.full(a.shape, -1e9, np.float32)
    for di, dj, add in offs:
        np.maximum(out, p[R + di:R + di + n0, R + dj:R + dj + n1] + add, out=out)
    return out


def _erode(a, R, offs, fill):
    p = np.pad(a, R, mode="constant", constant_values=fill)
    n0, n1 = a.shape
    out = np.full(a.shape, 1e9, np.float32)
    for di, dj, add in offs:
        np.minimum(out, p[R + di:R + di + n0, R + dj:R + dj + n1] - add, out=out)
    return out


def machinable(h, cell, Q, floor):
    """the surface the bit leaves behind (>= h everywhere).
    centre(p) = lowest the tool centre can go at p without cutting into the
                design  = max over the footprint of h + ball profile (dilation)
    cut(q)    = lowest point of all tool positions that pass over q (erosion)
    Off the edge of the stock the tool can go down to the floor."""
    r = 0.5 * (Q["tool"] + max(Q["clearance"], 0.0))
    ball = Q["ball"] > 0.5
    R, offs = _kernel(r, cell, ball)
    big = np.pad(h, R, mode="constant", constant_values=floor)
    centre = _dilate(big, R, offs, floor)                       # (n+2R)^2, centre = tip + r
    if Q["fluteLen"] > 0:
        # the holder above the flutes must also clear the highest foam under it
        Rh, hoffs = _kernel(0.5 * Q["holderDia"], cell, False)
        hoffs = [(i, j, np.float32(0.0)) for (i, j, _a) in hoffs]
        top = _dilate(big, Rh, hoffs, floor)                    # highest foam under holder
        centre = np.maximum(centre, top - Q["fluteLen"] + r)
    s = _erode(centre, R, offs, 1e9)[R:-R, R:-R]
    if Q["minRidge"] > 0:
        # opening: peaks narrower than minRidge come down, the rest stays
        rr = 0.5 * Q["minRidge"]
        R2, offs2 = _kernel(rr, cell, True)
        er = _erode(np.pad(s, R2, mode="edge"), R2, offs2, 1e9)
        s = np.minimum(s, _dilate(er, R2, offs2, -1e9)[R2:-R2, R2:-R2])
    return np.clip(s, floor, 0.0).astype(np.float32)


# --------------------------------------------------------------------------
# outputs
# --------------------------------------------------------------------------
def heightfield_solid(G, z, floor_z, cut=None):
    """closed triangle mesh: top grid, walls, flat bottom at -T.
    With a cut field (> 0 kept) the grid triangles are clipped exactly on
    cut = 0, so removed areas are gone and the outline is a smooth wall.
    Returns (verts, tris, outline loops [(n,2) arrays])."""
    nx, ny = z.shape
    X, Y = np.meshgrid(G.x, G.y, indexing="ij")
    top = np.stack([X.ravel(), Y.ravel(), z.ravel()], 1)
    idx = np.arange(nx * ny).reshape(nx, ny)
    a, b = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel()
    c, d = idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    tri = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)], 0)     # +z up
    if cut is None or cut.min() > 0:
        tris = [tri]
        ring = np.concatenate([idx[:, 0], idx[-1, 1:], idx[-2::-1, -1], idx[0, -2:0:-1]])
        bot = top[ring].copy()
        bot[:, 2] = -G.T
        nb = len(top)
        verts = np.concatenate([top, bot], 0)
        k = np.arange(len(ring))
        k2 = (k + 1) % len(ring)
        t0, t1 = ring[k], ring[k2]
        b0, b1 = nb + k, nb + k2
        tris += [np.stack([t0, b0, b1], 1), np.stack([t0, b1, t1], 1)]
        centre = len(verts)
        verts = np.concatenate([verts, [[G.W / 2, G.H / 2, -G.T]]], 0)
        tris.append(np.stack([np.full(len(k), centre), b1, b0], 1))
        loop = np.array([[0, 0], [G.W, 0], [G.W, G.H], [0, G.H]], np.float64)
        return verts.astype(np.float32), np.concatenate(tris, 0).astype(np.int64), [loop]
    f = cut.ravel().astype(np.float64)
    f = np.where(np.abs(f) < 1e-7, -1e-7, f)
    ins = f[tri] > 0
    n_in = ins.sum(1)
    nv = len(top)
    new_pts = []                                   # edge points, keyed by edge
    keys = {}

    def edge_pts(p, q):
        """ids of the cut points on edges p-q (p inside, q outside)"""
        lo, hi = np.minimum(p, q), np.maximum(p, q)
        key = lo.astype(np.int64) * nv + hi
        uk, inv = np.unique(key, return_inverse=True)
        ids = np.empty(len(uk), np.int64)
        fresh = []
        for n_, kk in enumerate(uk.tolist()):
            j = keys.get(kk)
            if j is None:
                j = nv + len(keys)
                keys[kk] = j
                fresh.append(n_)
            ids[n_] = j
        if fresh:
            fresh = np.array(fresh)
            l2, h2 = uk[fresh] // nv, uk[fresh] % nv
            t = (f[l2] / (f[l2] - f[h2]))[:, None]
            new_pts.append(top[l2] + t * (top[h2] - top[l2]))
        return ids[inv.ravel()]

    out = [tri[n_in == 3]]
    # one vertex inside: rotate it to the front
    m1 = tri[n_in == 1]
    if len(m1):
        k = np.argmax(ins[n_in == 1], axis=1)
        r = np.arange(len(m1))
        v0, v1, v2 = m1[r, k], m1[r, (k + 1) % 3], m1[r, (k + 2) % 3]
        out.append(np.stack([v0, edge_pts(v0, v1), edge_pts(v0, v2)], 1))
    # two inside: rotate the outside one to the back
    m2 = tri[n_in == 2]
    if len(m2):
        k = np.argmin(ins[n_in == 2], axis=1)
        r = np.arange(len(m2))
        v0, v1, v2 = m2[r, (k + 1) % 3], m2[r, (k + 2) % 3], m2[r, k]
        p12, p20 = edge_pts(v1, v2), edge_pts(v0, v2)
        out.append(np.stack([v0, v1, p12], 1))
        out.append(np.stack([v0, p12, p20], 1))
    T = np.concatenate(out, 0).astype(np.int64)
    V = np.concatenate([top] + new_pts, 0) if new_pts else top
    NV = len(V)
    # boundary edges = used by one triangle only; they run counter-clockwise
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]], 0)
    fwd = e[:, 0] * NV + e[:, 1]
    rev = e[:, 1] * NV + e[:, 0]
    be = e[~np.isin(fwd, rev)]
    u, v = be[:, 0], be[:, 1]
    walls = [np.stack([u, NV + u, NV + v], 1), np.stack([u, NV + v, v], 1)]
    bottom = T[:, [0, 2, 1]] + NV
    Vb = V.copy()
    Vb[:, 2] = -G.T
    verts = np.concatenate([V, Vb], 0)
    tris = np.concatenate([T] + walls + [bottom], 0)
    # chain the boundary edges into closed outline loops
    nxt = {}
    for a_, b_ in zip(u.tolist(), v.tolist()):
        nxt.setdefault(a_, []).append(b_)
    loops = []
    while nxt:
        start = next(iter(nxt))
        cur, pts = start, []
        while cur in nxt:
            pts.append(cur)
            lst = nxt[cur]
            n2 = lst.pop()
            if not lst:
                del nxt[cur]
            cur = n2
            if cur == start:
                break
        if len(pts) > 2:
            loops.append(V[np.array(pts), :2].astype(np.float64))
    return verts.astype(np.float32), tris, loops


def write_outline(stem, loops, W, H):
    """outline loops (inches) as DXF (R12 polylines) and SVG"""
    with open(stem + "_outline.dxf", "w") as fo:
        fo.write("0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n1\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n")
        for L in loops:
            fo.write("0\nPOLYLINE\n8\nOUTLINE\n66\n1\n70\n1\n10\n0\n20\n0\n30\n0\n")
            for x, y in L:
                fo.write("0\nVERTEX\n8\nOUTLINE\n10\n%.4f\n20\n%.4f\n30\n0\n" % (x, y))
            fo.write("0\nSEQEND\n8\nOUTLINE\n")
        fo.write("0\nENDSEC\n0\nEOF\n")
    with open(stem + "_outline.svg", "w") as fo:
        fo.write('<svg xmlns="http://www.w3.org/2000/svg" width="%gin" height="%gin" viewBox="0 0 %g %g">\n'
                 % (W, H, W, H))
        d = " ".join("M" + " L".join("%.4f,%.4f" % (x, H - y) for x, y in L) + " Z" for L in loops)
        fo.write('<path d="%s" fill="none" stroke="black" stroke-width="0.01" fill-rule="evenodd"/>\n</svg>\n' % d)


def write_stl(path, V, T):
    p = V[T]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= np.sqrt((n * n).sum(1))[:, None] + 1e-12
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n
    rec["v"] = p
    with open(path, "wb") as f:
        f.write(b"cnc relief (inches)".ljust(80, b" "))
        f.write(struct.pack("<I", len(T)))
        f.write(rec.tobytes())


def write_png16(path, img):
    """16-bit grayscale PNG, img in 0..1, row 0 = top of the image"""
    a = (np.clip(img, 0, 1) * 65535 + 0.5).astype(">u2")
    h, w = a.shape
    raw = b"".join(b"\x00" + a[r].tobytes() for r in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 0, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 6)))
        f.write(chunk(b"IEND", b""))


def as_image(a):
    """(nx, ny) grid -> image rows (y up = image up)"""
    return a.T[::-1]


# --------------------------------------------------------------------------
# main entry
# --------------------------------------------------------------------------
def run(settings, cnc=None, progress=None, cache=None):
    """settings: rock_field slider values. cnc: CNC_PARAMS overrides.
    Returns dict(grid, design, cnc, leftover, report)."""
    P = rf.complete_params(settings)
    Q = dict(CNC_DEFAULTS)
    Q.update(dict((k, float(v)) for k, v in (cnc or {}).items() if k in Q))
    floor = -float(P["T"]) + float(P["base"])
    tm = {}
    t0 = time.time()
    if progress:
        progress("design", 0, 2)
    G, h, under, cut = design_heights(P, Q["cell"], cache)
    gone = cut <= 0
    cutout = float(gone.mean())
    tm["design"] = time.time() - t0
    t0 = time.time()
    if progress:
        progress("bit", 1, 2)
    if cutout > 0:
        # the outline is cut separately (profile); the bit may come in from there
        hb = np.where(gone, -G.T, h).astype(np.float32)
        s = np.where(gone, -G.T, machinable(hb, Q["cell"], Q, -G.T)).astype(np.float32)
        s = np.maximum(s, np.where(gone, -G.T, h))
    else:
        s = machinable(h, Q["cell"], Q, floor)
    tm["bit"] = time.time() - t0
    left = np.where(gone, 0.0, s - h).astype(np.float32)
    area = float((left > 0.01).mean())
    vol = float(left.sum() * G.dx * G.dy)
    lines = [
        "%s   stock %.1f x %.1f x %.2f in   %s bit %.3f in (+%.3f clearance)%s" % (
            VERSION, G.W, G.H, G.T, "ball-nose" if Q["ball"] > 0.5 else "flat", Q["tool"],
            Q["clearance"], ("   flute %.2f in, holder %.2f in" % (Q["fluteLen"], Q["holderDia"])
                             if Q["fluteLen"] > 0 else "")),
        "design: %s   grid %d x %d at %.3f in   relief %.2f in (floor at %.2f)" % (
            "exact height map (terrain + melt)" if is_heightfield(P) else
            "voxel field, undercuts removed in %.1f %% of columns" % (100 * under),
            G.nx, G.ny, Q["cell"], float(h.max() - h.min()), floor),
        "bit can't follow: %.1f %% of the area by more than 0.01 in, max %.3f in, %.2f in3 of foam left on" % (
            100 * area, float(left.max()), vol),
        ("cut-out: %.1f %% of the panel removed. Outline written as _outline.dxf / .svg "
         "(profile cut, full depth %.2f in)" % (100 * cutout, G.T)) if cutout > 0
        else "no cut-out (full rectangle)",
        "time  " + "  ".join("%s %.1fs" % kv for kv in tm.items()),
    ]
    return dict(grid=G, design=h, cnc=s, leftover=left, params=P, cnc_params=Q,
                floor=floor, cut=cut, cutout=cutout, report="\n".join(lines))


def _load_settings(arg):
    t = arg.strip()
    if t.startswith("{"):
        return json.loads(t), None
    with open(t) as f:
        return json.load(f), t


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    settings, path = _load_settings(sys.argv[1])
    cnc = {}
    for a in sys.argv[2:]:
        if "=" in a:
            k, v = a.split("=", 1)
            if k in CNC_DEFAULTS:
                cnc[k] = float(v)
            else:
                settings[k] = float(v)
    res = run(settings, cnc)
    print(res["report"])
    if path:
        stem = os.path.splitext(path)[0]
    else:
        os.makedirs(os.path.join(HERE, "cnc"), exist_ok=True)
        stem = os.path.join(HERE, "cnc", "rockfield_seed%d" % res["params"]["seed"])
    G, s, P = res["grid"], res["cnc"], res["params"]
    V, T, loops = heightfield_solid(G, s, -G.T, res["cut"])
    write_stl(stem + "_cnc.stl", V, T)
    if res["cutout"] > 0:
        write_outline(stem, loops, G.W, G.H)
    floor = res["floor"]
    write_png16(stem + "_cnc.png", as_image(np.where(res["cut"] > 0, (s - floor) / max(-floor, 1e-6), 0)))
    write_png16(stem + "_leftover.png", as_image(res["leftover"] / 0.25))
    with open(stem + "_cnc.txt", "w") as f:
        f.write(res["report"] + "\n\nsettings:\n" + json.dumps(settings) +
                "\ncnc:\n" + json.dumps(res["cnc_params"]) + "\n")
    print("wrote %s_cnc.stl  (%d triangles), _cnc.png, _leftover.png, _cnc.txt" % (stem, len(T)))
