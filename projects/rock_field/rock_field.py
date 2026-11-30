#! python3
# r: numpy
# -*- coding: utf-8 -*-
"""
ROCK FIELD  -  volumetric erosion relief for a foam panel
==========================================================
Grasshopper Python 3 component (Rhino 8). Also runs on its own for testing:
    python rock_field.py W=12 H=12 res=0.05 --npz out.npz

Units: inches. Stock = W x H x T, top face at z = 0, back face at z = -T.

WHY A 3D FIELD
  The previous relief scripts store one height per (x, y), so a pocket can
  only go straight down. Here every point of the block holds a value
  rho(x, y, z): > 0 foam, < 0 air. That allows caves wider than their mouth,
  overhanging ledges and drips hanging under them. A surface-nets mesher turns
  rho = 0 into a closed mesh. A later CNC pass will flatten the undercuts.

PIPELINE  (each stage cached, so a late slider does not redo early stages)
  1 TERRAIN   domain-warped hills and valleys, the large "field"
    ZONES     a master mask: where the heavy erosion lives. Caves, honeycomb,
              drips and strong strata concentrate there; the rest stays calm.
  2 STRATA    hard / soft rock bands. Soft bands recede, hard caps stay as
              ledges and fins. Bands run perpendicular to gravity.
    FLUTES    runnels that follow gravity (or the downhill slope)
  3 CAVES     big scooped hollows (Remarkable Rocks): ellipsoids stamped
              below the surface, oriented by the surface normal, chamber
              wider than the mouth, lumpy walls
  4 HONEYCOMB tafoni: 3D Voronoi cells hollowed into cups with thin walls,
              lips pinched (undercut), small cells nested in the big ones
  5 MELT      material sags along gravity in drip fingers (melty look),
              thin slivers removed, then the whole field is softened
  6 CLIP      stock box, solid back plate, floating crumbs removed

GRAVITY
  wall = on   panel hangs on a wall, down = -Y. Strata are horizontal lines
              across the face, drips run down the face.
  wall = off  panel lies flat, down = -Z. Strata become terraces, flutes run
              downhill, drips only hang from cave ceilings and overhangs.

GRASSHOPPER SETUP
  1 Python 3 Script component, paste this file.
  2 One input named  x   (List Access, no type hint). Leave it unconnected:
    the component builds its own slider panel (like the C# version) and
    wires it into x. Delete the sliders to rebuild them with new defaults.
  3 Outputs named   mesh, box, info
  numpy installs itself the first time (the "# r:" line). No scipy needed.
"""

import math
import time

import numpy as np

# numpy only. No scipy and no numpy.random: Windows Smart App Control blocks
# some of their compiled files (seen: numpy/random/_pcg64), so the few image
# operations needed are written below in plain numpy.

VERSION = "rock_field 0.4"

# --------------------------------------------------------------------------
# PARAMETERS   (group, name, default, min, max, decimals, description)
#              decimals: 0 = integer slider, -1 = boolean toggle
# --------------------------------------------------------------------------
PARAMS = [
    ("RUN", "run", 0, 0, 1, -1, "Compute. Off while you set sliders; the build goes stage by stage"),
    # ------------------------------------------------------------------ STOCK
    ("STOCK", "W", 24, 2, 48, 1, "Panel width X (in)"),
    ("STOCK", "H", 24, 2, 48, 1, "Panel height Y (in)"),
    ("STOCK", "T", 2.0, 0.5, 6, 2, "Foam thickness (in). Never exceeded"),
    ("STOCK", "res", 0.1, 0.02, 0.3, 3, "Voxel size (in). 0.1 explore (~6 s), 0.06 detail (~30 s)"),
    ("STOCK", "base", 0.3, 0.05, 1.5, 2, "Solid back plate kept under everything (in)"),
    ("STOCK", "scale", 1.0, 0.25, 3, 2, "Multiplies every feature size"),
    ("STOCK", "wall", 1, 0, 1, -1, "On: hangs on a wall (down = -Y). Off: lies flat (down = -Z)"),
    ("STOCK", "seed", 1, 0, 999, 0, "Re-rolls every random layer"),
    # ---------------------------------------------------------------- TERRAIN
    ("TERRAIN", "terRelief", 1.2, 0, 5, 2, "Depth of hills and valleys (in)"),
    ("TERRAIN", "terSize", 8.0, 1, 30, 2, "Size of the hills (in)"),
    ("TERRAIN", "terOct", 4, 1, 7, 0, "Detail levels of the terrain"),
    ("TERRAIN", "terWarp", 0.7, 0, 2, 2, "Domain warp: flowing, molten hills"),
    ("TERRAIN", "terRidge", 0.35, 0, 1, 2, "0 round hills -> 1 sharp ridges"),
    ("TERRAIN", "terPow", 1.3, 0.3, 4, 2, "Valley shape. High = broad low fields, narrow peaks"),
    # ------------------------------------------------------------------ MACRO
    # a second, much larger landform the fine terrain rides on. Independent of
    # terSize, so the texture can stay dense while the piece as a whole rolls.
    ("MACRO", "macRelief", 1.2, 0, 5, 2, "Height of the big landforms (in). Lows are squeezed above the plate, never cropped"),
    ("MACRO", "macSize", 20.0, 4, 80, 1, "Size of the big landforms (in)"),
    ("MACRO", "macWarp", 0.6, 0, 2, 2, "Domain warp of the big forms: meandering, organic"),
    ("MACRO", "macRidge", 0.3, 0, 1, 2, "0 rolling swells -> 1 mountain ridges"),
    ("MACRO", "macDune", 0.4, 0, 1, 2, "Dune ridges: gentle windward slope, steep lee face"),
    ("MACRO", "macWind", 30, 0, 359, 0, "Wind direction for the dunes (deg, 0 = +X)"),
    ("MACRO", "macTex", 0.35, -1, 1, 2, "+ texture strongest on the highs (sand fills lows), - on the lows"),
    ("MACRO", "macSeed", 0, 0, 999, 0, "Re-rolls only the big landforms (texture stays)"),
    # ----------------------------------------------------------------- BOTTOM
    # the combined surface is fitted above the back plate first: the lows are
    # squeezed (texture kept, just flatter), never cropped. Then 'sink' can
    # pull the big lows further down, and 'cutOut' removes what passes the
    # plate level, so the outline follows the organic landforms.
    ("BOTTOM", "lowGap", 0.1, 0, 1, 2, "Foam always left above the back plate at the lowest point (in)"),
    ("BOTTOM", "lowSquash", 0.25, 0, 1, 2, "Fitting: 0 shrink all heights evenly -> 1 keep the top, squeeze only the lows"),
    ("BOTTOM", "sinkAmt", 0.0, 0, 3, 2, "Pull the lows of the big landforms further down (in)"),
    ("BOTTOM", "sinkFocus", 0.5, 0, 1, 2, "0 the whole low half sinks -> 1 only the deepest lows"),
    ("BOTTOM", "cutSmooth", 0.3, 0, 2, 2, "Smooths the cut-out outline (in). 0 = follows every texture wiggle"),
    ("BOTTOM", "cutOut", 1, 0, 1, -1, "On: what sinks below the back plate is removed (cut-out outline). Off: rests on the plate"),
    # ------------------------------------------------------------------ ZONES
    ("ZONES", "zoneSize", 7.0, 1, 30, 2, "Size of the eroded patches vs calm areas (in)"),
    ("ZONES", "zoneCover", 0.5, 0, 1, 2, "Share of the panel that is heavily eroded"),
    ("ZONES", "zoneEdge", 0.2, 0.02, 1, 2, "Softness of the patch borders"),
    ("ZONES", "zoneTerrain", 0.3, -1, 1, 2, "+ erode the high ground, - erode the valleys"),
    # ----------------------------------------------------------------- STRATA
    ("STRATA", "strDepth", 0.55, 0, 1.5, 2, "How far soft layers recede (in). Deep = thin fins"),
    ("STRATA", "strThick", 1.0, 0.1, 4, 2, "Average layer thickness (in)"),
    ("STRATA", "strCap", 0.18, 0.02, 0.6, 2, "Hard cap share of a layer. Low = sharp lips"),
    ("STRATA", "strVar", 0.7, 0, 1, 2, "Hardness difference between layers"),
    ("STRATA", "strWarp", 0.6, 0, 3, 2, "Layers bend and fold (in)"),
    ("STRATA", "strDip", 0.6, -3, 3, 2, "Layers tilt into the depth: undercut ledges"),
    ("STRATA", "strCalm", 0.3, 0, 1, 2, "Strata strength outside the erosion zones"),
    # ----------------------------------------------------------------- FLUTES
    ("FLUTES", "fluDepth", 0.12, 0, 0.8, 2, "Depth of the runnels (in)"),
    ("FLUTES", "fluSpace", 0.45, 0.1, 3, 2, "Spacing of the runnels (in)"),
    ("FLUTES", "fluSharp", 1.5, 0.3, 6, 2, "Runnel profile. High = narrow grooves, broad ribs"),
    ("FLUTES", "fluSlope", 0.3, 0, 1, 2, "0 follow gravity -> 1 follow the terrain slope"),
    # ------------------------------------------------------------------ CAVES
    ("CAVES", "cavAmt", 0.45, 0, 1, 2, "Density of the big scooped hollows"),
    ("CAVES", "cavSize", 2.6, 0.2, 8, 2, "Cell size of the largest hollows (in)"),
    ("CAVES", "cavLevels", 2, 0, 5, 0, "Generations, each smaller"),
    ("CAVES", "cavShrink", 0.5, 0.3, 0.8, 2, "Size ratio between generations"),
    ("CAVES", "cavRadius", 0.5, 0.2, 1.0, 2, "Hollow radius as share of its cell. >0.5 merges"),
    ("CAVES", "cavMouth", 0.6, 0, 1.2, 2, "Centre depth / radius. High = narrow mouth, big chamber"),
    ("CAVES", "cavStretch", 1.3, 0.4, 3, 2, "Elongation along gravity"),
    ("CAVES", "cavCluster", 0.5, 0, 1, 2, "0 everywhere -> 1 tight patches"),
    ("CAVES", "cavStrata", 0.4, 0, 1, 2, "Hollows prefer soft layers"),
    ("CAVES", "cavRim", 0.25, 0, 1, 2, "Rounding of rims (share of radius)"),
    ("CAVES", "cavRough", 0.25, 0, 1, 2, "Irregular, lumpy hollow walls (share of radius)"),
    # -------------------------------------------------------------- HONEYCOMB
    ("HONEYCOMB", "hcAmt", 0.85, 0, 1, 2, "Share of cells that are hollowed"),
    ("HONEYCOMB", "hcSize", 0.9, 0.1, 3, 2, "Cell size of the first generation (in)"),
    ("HONEYCOMB", "hcLevels", 2, 0, 4, 0, "Generations; small cells nest in the walls of big ones"),
    ("HONEYCOMB", "hcShrink", 0.45, 0.25, 0.8, 2, "Size ratio between generations"),
    ("HONEYCOMB", "hcWall", 0.1, 0.03, 0.4, 2, "Wall thickness as share of the cell"),
    ("HONEYCOMB", "hcDepth", 1.0, 0.1, 2, 2, "Cup depth as share of the cell"),
    ("HONEYCOMB", "hcRound", 0.4, 0, 1, 2, "0 polygonal Voronoi cells -> 1 round cells, thick nodes"),
    ("HONEYCOMB", "hcPinch", 0.3, 0, 1, 2, "Mouth narrower than the chamber (undercut)"),
    ("HONEYCOMB", "hcStretch", 1.3, 0.4, 3, 2, "Elongation along gravity"),
    ("HONEYCOMB", "hcCluster", 0.3, 0, 1, 2, "0 everywhere -> 1 tight patches"),
    ("HONEYCOMB", "hcStrata", 0.6, 0, 1, 2, "Cells line up in soft layers"),
    # ------------------------------------------------------------------- MELT
    ("MELT", "sagLen", 0.6, 0, 3, 2, "How far material drips along gravity (in)"),
    ("MELT", "sagDrips", 0.8, 0, 1, 2, "0 whole surface sags -> 1 only drip fingers"),
    ("MELT", "dripSize", 0.35, 0.05, 2, 2, "Spacing of drip fingers (in)"),
    ("MELT", "melt", 0.035, 0, 0.5, 3, "Final softening radius (in)"),
    # ----------------------------------------------------------------- OUTPUT
    ("OUTPUT", "clean", 1, 0, 1, -1, "Remove floating pieces"),
    ("OUTPUT", "showBox", 1, 0, 1, -1, "Output the stock box as curves"),
]

DEFAULTS = dict((p[1], p[2]) for p in PARAMS)
SPEC = dict((p[1], p) for p in PARAMS)


def complete_params(raw=None):
    P = dict(DEFAULTS)
    for k, v in (raw or {}).items():
        if k not in SPEC:
            continue
        dec = SPEC[k][5]
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f != f:
            continue
        if dec == -1:
            P[k] = 1 if f > 0.5 else 0
        elif dec == 0:
            P[k] = int(round(f))
        else:
            P[k] = f
    return P


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smin(a, b, k):
    """polynomial smooth minimum (k in world units)"""
    if k <= 0.0:
        return np.minimum(a, b)
    h = np.clip(k - np.abs(a - b), 0.0, None) / k
    return np.minimum(a, b) - h * h * k * 0.25


class _Rng(object):
    """deterministic random numbers without numpy.random (splitmix64 hash of
    a counter). Same seed -> same numbers on every machine."""

    def __init__(self, seed):
        self.s = np.uint64(seed & 0xFFFFFFFFFFFF)
        self.n = 0

    def _u64(self, count):
        with np.errstate(over="ignore"):
            z = (np.arange(self.n, self.n + count, dtype=np.uint64) + self.s * np.uint64(0x9E3779B97F4A7C15))
            z = z * np.uint64(0xBF58476D1CE4E5B9) + np.uint64(0x94D049BB133111EB)
            z ^= z >> np.uint64(30)
            z *= np.uint64(0xBF58476D1CE4E5B9)
            z ^= z >> np.uint64(27)
            z *= np.uint64(0x94D049BB133111EB)
            z ^= z >> np.uint64(31)
        self.n += count
        return z

    def rand(self, *shape):
        cnt = int(np.prod(shape)) if shape else 1
        v = (self._u64(cnt) >> np.uint64(11)).astype(np.float64) / float(1 << 53)
        return v.reshape(shape) if shape else float(v[0])

    def randint(self, lo, hi, size):
        return lo + (self._u64(size) % np.uint64(hi - lo)).astype(np.int64)

    def permutation(self, n):
        return np.argsort(self.rand(n), kind="stable")


def _rng(*keys):
    s = 0x9E3779B1
    for k in keys:
        s = (s * 1000003 + int(k) * 7919 + 12345) & 0x7FFFFFFF
    return _Rng(s)


# --------------------------------------------------------------------------
# small image toolkit (replaces scipy.ndimage)
# --------------------------------------------------------------------------
class ndi(object):
    @staticmethod
    def map_coordinates(arr, coords, order=1, mode="nearest"):
        """linear interpolation of a 2D/3D array at fractional indices (clamped)"""
        coords = [np.asarray(c, np.float64) for c in coords]
        lo, fr = [], []
        for ax, c in enumerate(coords):
            n = arr.shape[ax]
            c = np.clip(c, 0, n - 1)
            i0 = np.minimum(np.floor(c).astype(np.int64), max(n - 2, 0))
            lo.append(i0)
            fr.append(c - i0 if n > 1 else c * 0)
        out = 0.0
        dim = len(coords)
        for corner in range(1 << dim):
            w = 1.0
            idx = []
            for ax in range(dim):
                b = (corner >> ax) & 1
                n = arr.shape[ax]
                idx.append(np.minimum(lo[ax] + b, n - 1))
                w = w * (fr[ax] if b else 1.0 - fr[ax])
            out = out + w * arr[tuple(idx)]
        return out

    @staticmethod
    def gaussian_filter(arr, sigma, mode="nearest"):
        a = np.asarray(arr, np.float32)
        sig = sigma if hasattr(sigma, "__len__") else [sigma] * a.ndim
        for ax, sg in enumerate(sig):
            if sg <= 0.05:
                continue
            r = int(math.ceil(3.0 * sg))
            k = np.exp(-0.5 * (np.arange(-r, r + 1) / sg) ** 2).astype(np.float32)
            k /= k.sum()
            pad = [(0, 0)] * a.ndim
            pad[ax] = (r, r)
            p = np.pad(a, pad, mode="edge")
            out = np.zeros_like(a)
            n = a.shape[ax]
            for t, w in enumerate(k):
                sl = [slice(None)] * a.ndim
                sl[ax] = slice(t, t + n)
                out += w * p[tuple(sl)]
            a = out
        return a


def _edt_capped(mask, sampling, cap):
    """distance (in) from each True voxel to the nearest False voxel, exact
    up to `cap`, larger distances reported as `cap`. Separable squared
    distance with a window, so it costs (2K+1) slices per axis."""
    big = np.float32(cap * cap * 4.0 + 1.0)
    g = np.where(mask, big, np.float32(0.0)).astype(np.float32)
    for ax, s in enumerate(sampling):
        K = int(math.ceil(cap / s)) + 1
        src = g.copy()
        for d in range(1, min(K, g.shape[ax])):
            # min over shifts of the ORIGINAL squared distances along this axis
            add = np.float32((d * s) ** 2)
            n = g.shape[ax]
            a = [slice(None)] * g.ndim
            b = [slice(None)] * g.ndim
            a[ax] = slice(d, None)
            b[ax] = slice(0, n - d)
            np.minimum(g[tuple(a)], src[tuple(b)] + add, out=g[tuple(a)])
            a[ax] = slice(0, n - d)
            b[ax] = slice(d, None)
            np.minimum(g[tuple(a)], src[tuple(b)] + add, out=g[tuple(a)])
    return np.minimum(np.sqrt(g), np.float32(cap))


def _erode6(m):
    o = m.copy()
    o[1:] &= m[:-1]
    o[:-1] &= m[1:]
    o[:, 1:] &= m[:, :-1]
    o[:, :-1] &= m[:, 1:]
    o[:, :, 1:] &= m[:, :, :-1]
    o[:, :, :-1] &= m[:, :, 1:]
    return o


def _dilate6(m):
    o = m.copy()
    o[1:] |= m[:-1]
    o[:-1] |= m[1:]
    o[:, 1:] |= m[:, :-1]
    o[:, :-1] |= m[:, 1:]
    o[:, :, 1:] |= m[:, :, :-1]
    o[:, :, :-1] |= m[:, :, 1:]
    return o


def _connected_to(solid, seed):
    """voxels of `solid` reachable from `seed` (6-connected flood fill)"""
    reach = seed & solid
    for _ in range(20000):
        grown = _dilate6(reach) & solid
        if grown.sum() == reach.sum():
            return grown
        # several steps per check: cheaper than counting every time
        for _k in range(7):
            grown = _dilate6(grown) & solid
        reach = grown
    return reach


# --------------------------------------------------------------------------
# noise (vectorised, deterministic on every machine)
# --------------------------------------------------------------------------
_GX = np.array([1, -1, 1, -1, 1, -1, 1, -1, 0, 0, 0, 0, 1, 0, -1, 0], np.float32)
_GY = np.array([1, 1, -1, -1, 0, 0, 0, 0, 1, -1, 1, -1, 1, -1, 1, -1], np.float32)
_GZ = np.array([0, 0, 0, 0, 1, 1, -1, -1, 1, 1, -1, -1, 0, 1, 0, -1], np.float32)


class Perlin(object):
    def __init__(self, seed):
        r = _rng(seed, 17)
        p = r.permutation(256).astype(np.int32)
        self.p = np.concatenate([p, p])
        self.off = (r.rand(3) * 97.0).astype(np.float32)

    def noise(self, x, y, z):
        x = np.asarray(x, np.float32) + self.off[0]
        y = np.asarray(y, np.float32) + self.off[1]
        z = np.asarray(z, np.float32) + self.off[2]
        x, y, z = np.broadcast_arrays(x, y, z)
        fx, fy, fz = np.floor(x), np.floor(y), np.floor(z)
        X = fx.astype(np.int32) & 255
        Y = fy.astype(np.int32) & 255
        Z = fz.astype(np.int32) & 255
        x = x - fx
        y = y - fy
        z = z - fz
        u = x * x * x * (x * (x * 6 - 15) + 10)
        v = y * y * y * (y * (y * 6 - 15) + 10)
        w = z * z * z * (z * (z * 6 - 15) + 10)
        p = self.p
        A = p[X] + Y
        B = p[X + 1] + Y
        AA, AB, BA, BB = p[A] + Z, p[A + 1] + Z, p[B] + Z, p[B + 1] + Z

        def g(h, a, b, c):
            h = p[h] & 15
            return _GX[h] * a + _GY[h] * b + _GZ[h] * c
        x1, y1, z1 = x - 1, y - 1, z - 1
        a0 = g(AA, x, y, z) + u * (g(BA, x1, y, z) - g(AA, x, y, z))
        a1 = g(AB, x, y1, z) + u * (g(BB, x1, y1, z) - g(AB, x, y1, z))
        a2 = g(AA + 1, x, y, z1) + u * (g(BA + 1, x1, y, z1) - g(AA + 1, x, y, z1))
        a3 = g(AB + 1, x, y1, z1) + u * (g(BB + 1, x1, y1, z1) - g(AB + 1, x, y1, z1))
        b0 = a0 + v * (a1 - a0)
        b1 = a2 + v * (a3 - a2)
        return b0 + w * (b1 - b0)

    def fbm(self, x, y, z, octaves, gain=0.5, lac=2.03):
        s = 0.0
        a = 1.0
        n = 0.0
        f = 1.0
        for o in range(octaves):
            s = s + a * self.noise(x * f + o * 17.31, y * f - o * 9.73, z * f + o * 5.17)
            n += a
            a *= gain
            f *= lac
        return s / n


# --------------------------------------------------------------------------
# the grid
# --------------------------------------------------------------------------
class Grid(object):
    def __init__(self, P):
        r = float(P["res"])
        self.res = r
        self.W, self.H, self.T = float(P["W"]), float(P["H"]), float(P["T"])
        self.nx = int(round(self.W / r)) + 1
        self.ny = int(round(self.H / r)) + 1
        self.nz = int(round(self.T / r)) + 1
        self.x = np.linspace(0.0, self.W, self.nx).astype(np.float32)
        self.y = np.linspace(0.0, self.H, self.ny).astype(np.float32)
        self.z = np.linspace(-self.T, 0.0, self.nz).astype(np.float32)
        self.dx = self.W / (self.nx - 1)
        self.dy = self.H / (self.ny - 1)
        self.dz = self.T / (self.nz - 1)
        self.wall = bool(P["wall"])
        self.up = 1 if self.wall else 2            # axis that points up
        self.shape = (self.nx, self.ny, self.nz)

    def X(self):
        return self.x[:, None, None]

    def Y(self):
        return self.y[None, :, None]

    def Z(self):
        return self.z[None, None, :]

    def to_index(self, pts):
        """world points (N,3) -> fractional voxel indices (3,N)"""
        return np.stack([pts[:, 0] / self.dx, pts[:, 1] / self.dy,
                         (pts[:, 2] + self.T) / self.dz])


# --------------------------------------------------------------------------
# STAGE 1  terrain: H(x, y)
# --------------------------------------------------------------------------
def stage_terrain(P, G):
    sc = P["scale"]
    nz = Perlin(P["seed"] * 31 + 1)
    s = 1.0 / max(P["terSize"] * sc, 1e-3)
    X = G.x[:, None] * s
    Y = G.y[None, :] * s
    w = P["terWarp"]
    if w > 0:
        wx = nz.fbm(X * 0.7 + 11.3, Y * 0.7 + 3.1, 0.37, 3)
        wy = nz.fbm(X * 0.7 + 5.9, Y * 0.7 + 41.2, 0.71, 3)
        X = X + w * 1.4 * wx
        Y = Y + w * 1.4 * wy
    n = nz.fbm(X, Y, 1.9, int(P["terOct"]), gain=0.5)
    smooth = 0.5 + 0.5 * np.clip(n / 0.5, -1, 1)
    ridged = (1.0 - np.abs(np.clip(n / 0.5, -1, 1))) ** 2
    h = smooth * (1 - P["terRidge"]) + ridged * P["terRidge"]
    lo, hi = np.percentile(h, 0.5), np.percentile(h, 99.5)
    h = np.clip((h - lo) / max(hi - lo, 1e-6), 0, 1) ** P["terPow"]
    relief = min(P["terRelief"], G.T - P["base"] - 0.05)
    fine = -relief * (1.0 - h)                              # the dense texture, top at 0
    # big landforms, fitted above the back plate, then the optional sink / cut
    M = macro_landform(P, G)                                # 0 low .. 1 high
    if P["macRelief"] > 0 and P["macTex"] != 0:
        fine = fine * np.clip(1.0 + P["macTex"] * (2.0 * M - 1.0), 0.1, 2.0)
    total = fine - P["macRelief"] * (1.0 - M)
    Hf, cut = fit_bottom(P, G, total - total.max(), M)
    Hf = Hf.astype(np.float32)
    # master zone mask: where the heavy erosion (caves, honeycomb, drips) lives
    zs = 1.0 / max(P["zoneSize"] * sc, 1e-3)
    zn = nz.fbm(G.x[:, None] * zs + 71.3, G.y[None, :] * zs - 13.7, 4.4, 3)
    zn = 0.5 + 0.5 * np.clip(zn / 0.45, -1, 1)
    zt = P["zoneTerrain"]
    zn = zn * (1 - abs(zt)) + (h if zt >= 0 else 1 - h) * abs(zt)
    thr = np.percentile(zn, 100.0 * (1.0 - P["zoneCover"]))
    e = max(P["zoneEdge"], 0.02) * 0.5
    zone = smoothstep(thr - e * 0.5, thr + e * 0.5, zn).astype(np.float32)
    if P["zoneCover"] >= 0.999:
        zone[:] = 1.0
    if P["zoneCover"] <= 0.001:
        zone[:] = 0.0
    return Hf, zone, cut


def _unit(n):
    """noise -> zero mean, unit spread"""
    return (n - n.mean()) / max(float(n.std()), 1e-6)


def macro_landform(P, G):
    """the large-scale shape (0 = low, 1 = high): warped swells / mountain
    ridges, optionally carrying transverse dune ridges with a gentle windward
    slope and a steep lee face. Uses its own seed so the texture stays put."""
    if P["macRelief"] <= 0:
        return np.full((G.nx, G.ny), 1.0, np.float32)
    nz = Perlin(P["seed"] * 31 + 900 + P["macSeed"] * 7919)
    sz = max(P["macSize"] * P["scale"], 1e-3)
    s = 1.0 / sz
    X = G.x[:, None] * s + 0 * G.y[None, :]
    Y = G.y[None, :] * s + 0 * G.x[:, None]
    w = P["macWarp"]
    if w > 0:
        X, Y = (X + w * 1.2 * nz.fbm(X * 0.6 + 3.7, Y * 0.6 + 8.1, 0.13, 3),
                Y + w * 1.2 * nz.fbm(X * 0.6 + 21.4, Y * 0.6 + 1.9, 0.57, 3))
    n = nz.fbm(X, Y, 2.3, 3, gain=0.45)
    smooth = 0.5 + 0.5 * np.clip(n / 0.45, -1, 1)
    ridged = (1.0 - np.abs(np.clip(n / 0.45, -1, 1))) ** 2
    hills = smooth * (1 - P["macRidge"]) + ridged * P["macRidge"]
    d = P["macDune"]
    if d > 0:
        a = math.radians(P["macWind"])
        ca, sa = math.cos(a), math.sin(a)
        lam = 0.45 * sz                                       # dune spacing
        u = (G.x[:, None] * ca + G.y[None, :] * sa) / lam
        v = (-G.x[:, None] * sa + G.y[None, :] * ca) / lam
        # sinuous, breaking crests: phase bent by noise across the wind
        u = u + 0.55 * nz.fbm(v * 0.35 + 5.5, u * 0.15 + 2.2, 3.3, 3) * (1 + w)
        t = u - np.floor(u)
        lee = 0.22
        p = np.where(t < 1 - lee, t / (1 - lee), (1 - t) / lee)
        p = p * p * (3 - 2 * p)
        crest = 0.35 + 0.65 * smoothstep(-0.3, 0.35, nz.fbm(u * 0.4 + 9.1, v * 0.5 - 4.4, 7.7, 2))
        dunes = p * crest
        hills = hills * (1 - d) + (0.45 * hills + 0.55 * dunes) * d
    lo, hi = np.percentile(hills, 0.5), np.percentile(hills, 99.5)
    return np.clip((hills - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)


def squeeze_lows(x, a, knee):
    """monotone remap so min(x) lands exactly on a: values above a + knee
    are untouched, below it the slope eases off smoothly (no crease), so low
    ground keeps its texture, just flatter the deeper it goes."""
    m = float(x.min())
    if m >= a:
        return x
    s0 = min(a + knee, float(x.max()))
    if s0 <= a + 1e-6:
        return np.maximum(x, a)
    r = (s0 - m) / (s0 - a)                                 # > 1
    u = np.clip((s0 - x) / (s0 - m), 0.0, 1.0)
    y = s0 - (s0 - a) * (1.0 - (1.0 - u) ** r)
    return np.where(x > s0, x, y)


def fit_bottom(P, G, total, M):
    """total: height with the top at 0. Returns (height, cut) where cut is a
    height-like field in inches: > 0 foam kept, < 0 removed (cut-out)."""
    plate = -G.T + P["base"]
    D = G.T - P["base"]
    gap = min(max(P["lowGap"], 0.0), 0.9 * D)
    room = D - gap
    # 1) scale the whole relief evenly so (almost) all of it fits: field
    #    differences stay true everywhere. lowSquash keeps more of the top at
    #    full height and leaves more of the fitting to step 2.
    lowest = -float(np.percentile(total, 0.5))
    k = min(1.0, room / max(lowest, 1e-6))
    sq = P["lowSquash"]
    h = total * (k + (1.0 - k) * sq)
    # 2) whatever still sticks out below is eased in over a knee: the deepest
    #    lows keep their texture, just a bit flatter
    h = squeeze_lows(h, plate + gap, max(sq, 0.12) * room)
    keep = np.full(h.shape, 10.0, np.float32)
    if P["sinkAmt"] > 0:
        L = 1.0 - M                                         # lowness of the big forms
        th = 0.15 + 0.7 * P["sinkFocus"]
        q = np.clip((L - th) / max(1.0 - th, 1e-3), 0, 1)
        h = h - P["sinkAmt"] * q * q * (3 - 2 * q)
    if h.min() >= plate:
        return h, keep
    if P["cutOut"]:
        cut = (h - plate).astype(np.float32)
        if P["cutSmooth"] > 0:
            # smoother, stronger outline: no thin spits along the edge
            sg = P["cutSmooth"] * P["scale"]
            cut = ndi.gaussian_filter(cut, (sg / G.dx, sg / G.dy)).astype(np.float32)
        solid = cut > 0
        small = solid & ~_big_pieces(solid, 1.0 / (G.dx * G.dy))   # crumbs < 1 sq in
        cut[small] = -1.0
        return np.maximum(h, plate), cut
    # resting on the plate: a short soft landing instead of a hard crease
    k = 0.12
    hk = np.where(h > plate + k, h, plate + k * np.exp((h - plate - k) / k))
    return hk, keep


def _big_pieces(m, min_cells):
    """the 4-connected regions of a 2D mask with at least min_cells cells"""
    try:
        from scipy import ndimage as _sn
        lab, n = _sn.label(m)
        cnt = np.bincount(lab.ravel())
        ok = cnt >= min_cells
        ok[0] = False
        return ok[lab]
    except Exception:
        pass
    left = m.copy()
    out = np.zeros_like(m)
    for _ in range(400):
        if not left.any():
            break
        seed = np.zeros_like(m)
        seed.flat[np.argmax(left)] = True
        reach = seed
        while True:
            g = reach.copy()
            for _k in range(8):
                g2 = g.copy()
                g2[1:] |= g[:-1]
                g2[:-1] |= g[1:]
                g2[:, 1:] |= g[:, :-1]
                g2[:, :-1] |= g[:, 1:]
                g = g2 & left
            if g.sum() == reach.sum():
                break
            reach = g
        if reach.sum() >= min_cells:
            out |= reach
        left &= ~reach
    out |= left                       # ran out of patience: keep the rest
    return out


def zone_at(zone, G, pts):
    """sample the 2D zone mask at world points (N,3)"""
    return ndi.map_coordinates(zone, [pts[:, 0] / G.dx, pts[:, 1] / G.dy], order=1, mode="nearest")


# --------------------------------------------------------------------------
# STAGE 2  strata + flutes  ->  first 3D field
# --------------------------------------------------------------------------
def strata_coord(P, G):
    """up-coordinate of the layers, broadcastable to the grid"""
    sc = P["scale"]
    nz = Perlin(P["seed"] * 31 + 2)
    fs = 1.0 / max(4.0 * sc, 1e-3)
    if G.wall:
        # layers are lines of constant y, bent along x, tilted into z
        warp = nz.fbm(G.x * fs, 0.3, 0.6, 3)[:, None, None] * P["strWarp"] * sc
        return G.Y() + P["strDip"] * G.Z() + warp
    warp = nz.fbm(G.x[:, None] * fs, G.y[None, :] * fs, 0.6, 3)[:, :, None] * P["strWarp"] * sc
    return G.Z() + P["strDip"] * 0.15 * G.Y() + warp


def strata(P, G):
    """returns (carve depth, softness 0..1), both full 3D.
    Layers have random thickness (0.35x - 1.65x) and hardness. Inside a layer
    the rock gets softer upward and stops at a hard cap: the recess is deepest
    right under the cap, so the cap reads as a lip / shelf. The lip strength
    also fades in and out along the layer so ledges break up."""
    s = strata_coord(P, G)
    th = max(P["strThick"] * P["scale"], 1e-3)
    r = _rng(P["seed"], 61)
    nl = 4096
    thick = th * (0.35 + 1.3 * r.rand(nl))
    edges = np.concatenate([[0.0], np.cumsum(thick)]) - 0.5 * thick.sum()
    hard = r.rand(nl + 1)
    sf = s.ravel()
    L = np.clip(np.searchsorted(edges, sf, side="right") - 1, 0, nl - 1)
    f = ((sf - edges[L]) / thick[L]).reshape(s.shape)
    L = L.reshape(s.shape)
    soft_layer = 1.0 - P["strVar"] * hard[L]
    cap = max(P["strCap"], 0.02)
    prof = f ** 1.5 * (1.0 - smoothstep(1.0 - cap, 1.0, f))
    # along-layer modulation (x for the wall, x/y for flat)
    nz = Perlin(P["seed"] * 31 + 4)
    fs = 1.0 / max(2.5 * P["scale"], 1e-3)
    if G.wall:
        mod = nz.fbm(G.x[:, None, None] * fs, L * 0.37, 0.2, 2)
    else:
        mod = nz.fbm(G.x[:, None, None] * fs, G.y[None, :, None] * fs, L * 0.37, 2)
    mod = smoothstep(-0.35, 0.25, mod)
    soft = (soft_layer * prof * (0.25 + 0.75 * mod)).astype(np.float32)
    return soft * np.float32(P["strDepth"] * P["scale"]), soft


def gully(px, py, dx, dy, spacing, seed):
    """stripes that run along (dx, dy): sum of cosine waves from jittered
    cells, each wave across the local direction. Phase breaks between cells
    make them branch and merge like real runnels. ~[-1, 1]"""
    r = _rng(seed, 5)
    perm = r.randint(0, 1 << 30, 4096).astype(np.int64)
    qx = px / spacing
    qy = py / spacing
    ix = np.floor(qx)
    iy = np.floor(qy)
    fx = qx - ix
    fy = qy - iy
    ix = ix.astype(np.int64)
    iy = iy.astype(np.int64)
    acc = 0.0
    ws = 0.0
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            hsh = perm[((ix + di) * 73 + (iy + dj) * 1097) & 4095]
            jx = (hsh & 1023) / 1023.0
            jy = ((hsh >> 10) & 1023) / 1023.0
            ox = fx - di - jx
            oy = fy - dj - jy
            w = np.exp(-(ox * ox + oy * oy) * 1.6)
            ph = (ox * (-dy) + oy * dx) * (2.0 * math.pi)
            acc = acc + w * np.cos(ph)
            ws = ws + w
    return acc / ws


def stage_field(P, G, Hf, zone):
    sc = P["scale"]
    rho = Hf[:, :, None] - G.Z()                       # > 0 foam
    rho = np.broadcast_to(rho, G.shape).astype(np.float32).copy()
    carve, soft = strata(P, G)
    if P["strDepth"] > 0:
        # strata are strongest where the erosion zone is, faint banding elsewhere
        rho -= carve * (P["strCalm"] + (1 - P["strCalm"]) * zone[:, :, None])
    # ---- flutes: direction = gravity (in plane) blended with downhill
    if P["fluDepth"] > 0:
        gx, gy = np.gradient(Hf, G.dx, G.dy)
        slope = np.sqrt(gx * gx + gy * gy) + 1e-6
        dhx, dhy = -gx / slope, -gy / slope          # downhill
        if G.wall:
            bx, by = 0.0, -1.0
            k = P["fluSlope"]
        else:
            bx, by = dhx, dhy
            k = 1.0
        dx = bx * (1 - k) + dhx * k
        dy = by * (1 - k) + dhy * k
        L = np.sqrt(dx * dx + dy * dy) + 1e-6
        dx, dy = dx / L, dy / L
        sp = P["fluSpace"] * sc
        X = G.x[:, None] + 0 * G.y[None, :]
        Y = G.y[None, :] + 0 * G.x[:, None]
        v = 0.65 * gully(X, Y, dx, dy, sp, P["seed"] * 7 + 1) + \
            0.35 * gully(X, Y, dx, dy, sp * 0.5, P["seed"] * 7 + 2)
        groove = ((1.0 - np.clip(v, -1, 1)) * 0.5) ** P["fluSharp"]
        mask = 1.0 if G.wall else smoothstep(0.05, 0.4, slope)
        rho -= (P["fluDepth"] * sc * groove * mask).astype(np.float32)[:, :, None]
    return rho, soft


# --------------------------------------------------------------------------
# STAGE 3  alveoli (honeycomb / tafoni)
# --------------------------------------------------------------------------
def depth_field(rho, G, cap=2.0):
    """distance below the surface (in), > 0 inside the foam, < 0 in air.
    Exact up to `cap` inside and 4 voxels outside (nothing needs more)."""
    inside = rho > 0
    sp = (G.dx, G.dy, G.dz)
    d_in = _edt_capped(inside, sp, cap)
    d_out = _edt_capped(~inside, sp, 4.0 * G.res)
    return (d_in - d_out).astype(np.float32)


def stage_caves(P, G, rho, soft, zone):
    """honeycomb / tafoni pockets, stamped one by one as ellipsoids.
    Each generation: candidate centres on a jittered 3D lattice; keep the ones
    whose depth below the CURRENT surface is about alvMouth x their depth
    radius (so they open at the surface through a mouth narrower than the
    chamber). Every pocket is oriented by the local surface normal: deep along
    the normal, long along gravity. The next, smaller generation sees the walls
    and chambers of the previous one and eats into them."""
    levels = int(P["cavLevels"])
    if levels <= 0 or P["cavAmt"] <= 0:
        return rho, 0
    rho = rho.copy()
    sc = P["scale"]
    cl = Perlin(P["seed"] * 31 + 3)
    rough = Perlin(P["seed"] * 31 + 6)
    upv = np.zeros(3)
    upv[G.up] = 1.0
    floor_z = -G.T + P["base"] + G.res
    total = 0
    soft_max = max(float(soft.max()), 1e-6)
    for lev in range(levels):
        S = P["cavSize"] * sc * (P["cavShrink"] ** lev)
        if S < 2.0 * G.res:
            break
        depth = depth_field(rho, G)
        lo = np.floor(np.array([0.0, 0.0, -G.T]) / S).astype(int) - 1
        hi = np.floor(np.array([G.W, G.H, 0.0]) / S).astype(int) + 2
        n = hi - lo
        r = _rng(P["seed"], 101 + lev)
        jit = 0.1 + 0.8 * r.rand(n[0], n[1], n[2], 3)
        rad = P["cavRadius"] * S * (0.55 + 0.9 * r.rand(n[0], n[1], n[2]) ** 1.5)
        roll = r.rand(n[0], n[1], n[2])
        twist = r.rand(n[0], n[1], n[2]) - 0.5
        ci = np.stack(np.meshgrid(np.arange(n[0]), np.arange(n[1]), np.arange(n[2]),
                                  indexing="ij"), -1)
        cen = ((ci + lo + jit) * S).reshape(-1, 3)
        rad, roll, twist = rad.ravel(), roll.ravel(), twist.ravel()
        idx = G.to_index(cen)
        d0 = ndi.map_coordinates(depth, idx, order=1, mode="nearest")
        deep = 1.15                                     # chamber depth / radius
        ratio = d0 / (rad * deep)
        mouth = P["cavMouth"]
        cand = (ratio > mouth - 0.35) & (ratio < mouth + 0.2)
        if not cand.any():
            continue
        # clustering mask (only evaluated for candidates)
        s0 = ndi.map_coordinates(soft, idx[:, cand], order=1, mode="nearest") / soft_max
        cw = cen[cand]
        fq = 1.0 / (5.0 * sc)
        cn = cl.fbm(cw[:, 0] * fq, cw[:, 1] * fq, cw[:, 2] * fq + lev * 3.1, 2)
        cn = 0.5 + 0.5 * np.clip(cn / 0.4, -1, 1)
        c = P["cavCluster"]
        cm = (1 - c) + c * smoothstep(0.55 - 0.3 * c, 0.55 + 0.1 * c, cn)
        m = cm * ((1 - P["cavStrata"]) + P["cavStrata"] * np.sqrt(np.clip(s0, 0, 1)) * 1.6)
        zc = zone_at(zone, G, cw) ** 0.6
        prob = np.clip(P["cavAmt"] * m * zc * (0.8 + 0.35 * lev), 0, 1)
        keep = np.nonzero(cand)[0][roll[cand] < prob]
        if len(keep) == 0:
            continue
        # outward normals from the depth gradient
        gd = np.gradient(depth, G.dx, G.dy, G.dz)
        nrm = np.stack([-ndi.map_coordinates(g, idx[:, keep], order=1, mode="nearest")
                        for g in gd], 1)
        nrm /= np.sqrt((nrm * nrm).sum(1))[:, None] + 1e-9
        C = np.full(G.shape, 1e3, np.float32)
        k_merge = 0.12 * S
        for t, pi in enumerate(keep):
            if t % 64 == 0:
                _poll()
            c0 = cen[pi]
            nn = nrm[t]
            e1 = upv - nn * nn.dot(upv)
            L = math.sqrt(float(e1.dot(e1)))
            if L < 0.2:                                   # facing along gravity
                e1 = np.array([1.0, 0.0, 0.0]) - nn * nn[0]
                L = math.sqrt(float(e1.dot(e1)))
            e1 /= L
            # a little random twist so they are not all perfectly aligned
            e2 = np.cross(nn, e1)
            a = twist[pi] * 0.8
            e1, e2 = e1 * math.cos(a) + e2 * math.sin(a), -e1 * math.sin(a) + e2 * math.cos(a)
            rr = rad[pi]
            radii = np.array([rr * deep, rr * P["cavStretch"], rr])
            axes = np.stack([nn, e1, e2])                 # rows: local axes
            ext = np.sqrt(((axes * radii[:, None]) ** 2).sum(0)) + k_merge
            low = c0[2] - (ext[2] - k_merge)
            if low < floor_z:                             # keep the back plate whole
                f = (c0[2] - floor_z) / max(ext[2] - k_merge, 1e-6)
                if f < 0.45:
                    continue
                radii = radii * f
                ext = np.sqrt(((axes * radii[:, None]) ** 2).sum(0)) + k_merge
            i0 = max(0, int((c0[0] - ext[0]) / G.dx))
            i1 = min(G.nx, int((c0[0] + ext[0]) / G.dx) + 2)
            j0 = max(0, int((c0[1] - ext[1]) / G.dy))
            j1 = min(G.ny, int((c0[1] + ext[1]) / G.dy) + 2)
            k0 = max(0, int((c0[2] - ext[2] + G.T) / G.dz))
            k1 = min(G.nz, int((c0[2] + ext[2] + G.T) / G.dz) + 2)
            if i0 >= i1 or j0 >= j1 or k0 >= k1:
                continue
            px = (G.x[i0:i1] - c0[0])[:, None, None]
            py = (G.y[j0:j1] - c0[1])[None, :, None]
            pz = (G.z[k0:k1] - c0[2])[None, None, :]
            u = (px * axes[0, 0] + py * axes[0, 1] + pz * axes[0, 2]) / radii[0]
            v = (px * axes[1, 0] + py * axes[1, 1] + pz * axes[1, 2]) / radii[1]
            w = (px * axes[2, 0] + py * axes[2, 1] + pz * axes[2, 2]) / radii[2]
            d = (np.sqrt(u * u + v * v + w * w) - 1.0) * radii.min()
            if P["cavRough"] > 0:
                f = 1.0 / max(0.45 * rr, 1e-3)
                X3 = np.broadcast_to(G.x[i0:i1, None, None], d.shape) * f
                Y3 = np.broadcast_to(G.y[None, j0:j1, None], d.shape) * f
                Z3 = np.broadcast_to(G.z[None, None, k0:k1], d.shape) * f
                d = d + P["cavRough"] * rr * rough.fbm(X3, Y3, Z3 + lev * 7.7, 2) * 1.6
            sub = C[i0:i1, j0:j1, k0:k1]
            C[i0:i1, j0:j1, k0:k1] = smin(sub, d.astype(np.float32), k_merge)
            total += 1
        rim = P["cavRim"] * P["cavRadius"] * S
        rho = smin(rho, C, rim)
    return rho, total


# --------------------------------------------------------------------------
# STAGE 3b  honeycomb: Voronoi cups with thin walls
# --------------------------------------------------------------------------
def _cluster_mask(nz, pts, sc, cluster, lev):
    fq = 1.0 / (5.0 * sc)
    cn = nz.fbm(pts[..., 0] * fq, pts[..., 1] * fq, pts[..., 2] * fq + lev * 3.1, 2)
    cn = 0.5 + 0.5 * np.clip(cn / 0.4, -1, 1)
    return (1 - cluster) + cluster * smoothstep(0.55 - 0.3 * cluster, 0.55 + 0.1 * cluster, cn)


def stage_honeycomb(P, G, rho, soft, zone):
    """3D Voronoi cells in a skin under the surface. In a hollowed cell the
    foam is removed except a wall of thickness hcWall along the cell border,
    down to a bowl-shaped floor at hcDepth below the surface. Cells next to
    an un-hollowed cell keep a wall too, so patches have clean edges. Each
    generation is computed on the surface left by the previous one, so small
    cells nest inside the cups and walls of the big ones."""
    levels = int(P["hcLevels"])
    if levels <= 0 or P["hcAmt"] <= 0:
        return rho
    rho = rho.copy()
    sc = P["scale"]
    nzc = Perlin(P["seed"] * 31 + 5)
    soft_max = max(float(soft.max()), 1e-6)
    floor_z = -G.T + P["base"] + G.res
    for lev in range(levels):
        S = P["hcSize"] * sc * (P["hcShrink"] ** lev)
        if S < 3.0 * G.res:
            break
        cs = np.array([S, S, S])
        cs[G.up] *= P["hcStretch"]
        depth = depth_field(rho, G)
        depth = ndi.gaussian_filter(depth, 0.8)            # rounder cup floors
        D = P["hcDepth"] * S
        band = (depth > -1.5 * G.res) & (depth < 1.6 * D)
        I, J, K = np.nonzero(band)
        if len(I) == 0:
            continue
        lo = np.floor(np.array([0.0, 0.0, -G.T]) / cs).astype(int) - 2
        hi = np.floor(np.array([G.W, G.H, 0.0]) / cs).astype(int) + 3
        n = hi - lo
        r = _rng(P["seed"], 301 + lev)
        jit = 0.1 + 0.8 * r.rand(n[0], n[1], n[2], 3)
        roll = r.rand(n[0], n[1], n[2])
        dvar = 0.55 + 0.9 * r.rand(n[0], n[1], n[2])
        ci = np.stack(np.meshgrid(np.arange(n[0]), np.arange(n[1]), np.arange(n[2]),
                                  indexing="ij"), -1)
        cq = (ci + lo + jit)                               # centres, cell units
        cw = cq * cs
        # activation per cell: amount x cluster x soft layers
        cm = _cluster_mask(nzc, cw, sc, P["hcCluster"], lev + 7)
        idx = G.to_index(cw.reshape(-1, 3))
        s0 = ndi.map_coordinates(soft, idx, order=1, mode="nearest").reshape(n) / soft_max
        m = cm * ((1 - P["hcStrata"]) + P["hcStrata"] * np.sqrt(np.clip(s0, 0, 1)) * 1.6)
        zc = zone_at(zone, G, cw.reshape(-1, 3)).reshape(n)
        active = roll < np.clip(P["hcAmt"] * m * zc, 0, 1)
        # nearest two cells for every band voxel (chunked to cap memory)
        out = np.empty(len(I), np.float32)
        CH = 400000
        for a0 in range(0, len(I), CH):
            _poll()
            ii, jj, kk = I[a0:a0 + CH], J[a0:a0 + CH], K[a0:a0 + CH]
            q = np.stack([G.x[ii] / cs[0], G.y[jj] / cs[1], G.z[kk] / cs[2]], 1)
            b0 = np.floor(q).astype(np.int64) - lo
            d1 = np.full(len(ii), 1e9)
            d2 = np.full(len(ii), 1e9)
            c1 = np.zeros((len(ii), 3), np.int64)
            c2 = np.zeros((len(ii), 3), np.int64)
            for ox in (-1, 0, 1):
                for oy in (-1, 0, 1):
                    for oz in (-1, 0, 1):
                        c = b0 + (ox, oy, oz)
                        c = np.clip(c, 0, n - 1)
                        p = cq[c[:, 0], c[:, 1], c[:, 2]]
                        d = ((q - p) ** 2).sum(1)
                        closer = d < d1
                        mid = (~closer) & (d < d2)
                        d2 = np.where(closer, d1, np.where(mid, d, d2))
                        c2 = np.where(closer[:, None], c1, np.where(mid[:, None], c, c2))
                        d1 = np.where(closer, d, d1)
                        c1 = np.where(closer[:, None], c, c1)
            p1 = cq[c1[:, 0], c1[:, 1], c1[:, 2]]
            p2 = cq[c2[:, 0], c2[:, 1], c2[:, 2]]
            L = np.sqrt(((p2 - p1) ** 2).sum(1)) + 1e-9
            border = (d2 - d1) / (2.0 * L) * S              # distance to the wall plane
            f1 = np.sqrt(d1) * S
            act = active[c1[:, 0], c1[:, 1], c1[:, 2]]
            # bowl: deepest at the cell centre
            t = f1 / (f1 + border + 1e-9)
            Dc = D * dvar[c1[:, 0], c1[:, 1], c1[:, 2]] * (1.0 - 0.65 * t * t)
            dep = depth[ii, jj, kk]
            wall = max(P["hcWall"] * S, 2.5 * G.res)
            # pinch: the wall is thicker at the lip than down in the chamber
            u = np.clip(dep / np.maximum(Dc, 1e-6), 0, 1)
            wl = wall * (1.0 + 2.5 * P["hcPinch"] * (1.0 - u) ** 2) * (1.0 - 0.4 * P["hcPinch"] * u)
            wl = np.maximum(wl, 2.5 * G.res)
            kround = 0.25 * wall + 0.15 * D
            d_wall = wl * 0.5 - border
            # round cells: also stay inside a sphere around the cell centre,
            # which leaves thick nodes where several cells meet
            Rc = 0.5 * S * (1.15 - 0.3 * P["hcRound"]) * dvar[c1[:, 0], c1[:, 1], c1[:, 2]] ** 0.3
            d_round = f1 - Rc + wl * 0.5
            d_wall = d_wall * (1 - P["hcRound"]) + (-smin(-d_wall, -d_round, kround)) * P["hcRound"]
            dcav = -smin(-d_wall, -(dep - Dc), kround)    # smooth max
            # never dig below the back plate
            dcav = np.maximum(dcav, floor_z - G.z[kk])
            out[a0:a0 + CH] = np.where(act, dcav, 1e3)
        cur = rho[I, J, K]
        rho[I, J, K] = smin(cur, out, 0.2 * max(P["hcWall"] * S, 2.5 * G.res))
    return rho


# --------------------------------------------------------------------------
# STAGE 4  melt: sag along gravity, drip fingers, softening
# --------------------------------------------------------------------------
def drip_field(P, G):
    """0..1 on the plane across gravity: 1 at the centre of a drip finger"""
    sp = max(P["dripSize"] * P["scale"], 1e-3)
    r = _rng(P["seed"], 211)
    perm = r.randint(0, 1 << 30, 4096).astype(np.int64)
    if G.wall:
        a, b = G.x[:, None], G.z[None, :]
    else:
        a, b = G.x[:, None], G.y[None, :]
    a = a / sp
    b = b / sp
    ia, ib = np.floor(a), np.floor(b)
    fa, fb = a - ia, b - ib
    ia, ib = ia.astype(np.int64), ib.astype(np.int64)
    best = np.full(np.broadcast(a, b).shape, 9.0)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            hsh = perm[((ia + di) * 97 + (ib + dj) * 1301) & 4095]
            ja = (hsh & 1023) / 1023.0
            jb = ((hsh >> 10) & 1023) / 1023.0
            sz = 0.25 + 0.3 * ((hsh >> 20) & 1023) / 1023.0
            d = np.sqrt((fa - di - ja) ** 2 + (fb - dj - jb) ** 2) / sz
            best = np.minimum(best, d)
    return np.clip(1.0 - best, 0.0, 1.0) ** 0.7


def regularize(rho, G):
    """remove foam plates and air slits thinner than ~2 voxels. Below that
    the mesher cannot separate the two faces and the mesh shows cracks."""
    ins = rho > 0
    opened = _dilate6(_erode6(ins))
    closed = _erode6(_dilate6(opened))
    rho = rho.copy()
    rho[ins & ~closed] = -0.5 * G.res
    rho[~ins & closed] = 0.5 * G.res
    return rho


def stage_melt(P, G, rho, zone):
    """drips: material is copied downward along gravity and loses 'strength'
    as it goes. Where the loss is small (drip fingers, eroded zones) it
    hangs a long way below ledges and rims; elsewhere it barely moves."""
    rho = rho.copy()
    L = P["sagLen"] * P["scale"]
    if L > 0:
        f = drip_field(P, G).astype(np.float32)
        k = P["sagDrips"]
        reach = L * ((1 - k) * 0.35 + k * f) + 1e-3
        if G.wall:
            zr = (0.25 + 0.75 * zone)[:, :, None]                 # (nx, ny, 1)
            decay = 0.12 / (reach[:, None, :] * zr)                # (nx, ny, nz)
            acc = rho[:, -1, :].copy()
            for j in range(G.ny - 2, -1, -1):
                acc = np.maximum(rho[:, j, :], acc - G.dy * decay[:, j, :])
                rho[:, j, :] = acc
        else:
            decay = 0.12 / (reach * (0.25 + 0.75 * zone))          # (nx, ny)
            acc = rho[:, :, -1].copy()
            for kk in range(G.nz - 2, -1, -1):
                acc = np.maximum(rho[:, :, kk], acc - G.dz * decay)
                rho[:, :, kk] = acc
    rho = regularize(rho, G)
    m = max(P["melt"], 0.6 * G.res)
    sig = (m / G.dx, m / G.dy, m / G.dz)
    rho = ndi.gaussian_filter(rho, sig, mode="nearest").astype(np.float32)
    return rho


# --------------------------------------------------------------------------
# STAGE 5  clip to the stock, solid back, remove crumbs
# --------------------------------------------------------------------------
def stage_clip(P, G, rho, cut=None):
    rho = rho.copy()
    X, Y, Z = G.X(), G.Y(), G.Z()
    box = np.minimum(np.minimum(X, G.W - X), np.minimum(Y, G.H - Y))
    box = np.minimum(box, np.minimum(Z + G.T, -Z))
    box = box + 1e-3 * G.res          # stock faces fall exactly on grid nodes: nudge
    back = (-G.T + P["base"]) - Z
    if cut is not None and cut.min() < 0:
        # cut-out: no back plate there, vertical edge along the outline
        back = np.minimum(back, cut[:, :, None])
        rho = np.minimum(rho, cut[:, :, None])
    rho = np.maximum(rho, back)
    rho = np.minimum(rho, box).astype(np.float32)
    islands = 0
    if P["clean"]:
        solid = rho > 0
        seed = np.zeros_like(solid)
        seed[:, :, 0] = True                       # the back plate
        keep = _connected_to(solid, seed)
        gone = solid & ~keep
        islands = int(gone.sum())
        rho[gone] = -0.5 * G.res
    return rho, islands


# --------------------------------------------------------------------------
# surface nets: closed quad mesh of rho = 0
# --------------------------------------------------------------------------
_CORNERS = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0),
            (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)]
_EDGES = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7),
          (0, 4), (1, 5), (2, 6), (3, 7)]


def surface_nets(rho, G, smooth_iters=1):
    v = np.pad(rho, 1, mode="constant", constant_values=-1.0).astype(np.float32)
    ins = v > 0
    s = ins.astype(np.int8)
    cnt = np.zeros(tuple(n - 1 for n in v.shape), np.int8)
    for (a, b, c) in _CORNERS:
        cnt += s[a:a + cnt.shape[0], b:b + cnt.shape[1], c:c + cnt.shape[2]]
    act = (cnt > 0) & (cnt < 8)
    I, J, K = np.nonzero(act)
    na = len(I)
    vid = np.full(act.shape, -1, np.int32)
    vid[I, J, K] = np.arange(na, dtype=np.int32)
    vals = np.stack([v[I + a, J + b, K + c] for (a, b, c) in _CORNERS], 1)
    cpos = np.array(_CORNERS, np.float32)
    acc = np.zeros((na, 3), np.float32)
    num = np.zeros(na, np.float32)
    for (e0, e1) in _EDGES:
        va, vb = vals[:, e0], vals[:, e1]
        m = (va > 0) != (vb > 0)
        t = np.where(m, va / np.where(m, va - vb, 1.0), 0.0)
        acc += m[:, None] * (cpos[e0] + t[:, None] * (cpos[e1] - cpos[e0]))
        num += m
    local = acc / np.maximum(num, 1)[:, None]
    gi = np.stack([I, J, K], 1).astype(np.float32) + local - 1.0      # unpadded index
    verts = np.empty_like(gi)
    verts[:, 0] = gi[:, 0] * G.dx
    verts[:, 1] = gi[:, 1] * G.dy
    verts[:, 2] = gi[:, 2] * G.dz - G.T
    faces = []
    # x edges
    e = ins[:-1, 1:-1, 1:-1] != ins[1:, 1:-1, 1:-1]
    i, j, k = np.nonzero(e)
    j += 1
    k += 1
    q = np.stack([vid[i, j - 1, k - 1], vid[i, j, k - 1], vid[i, j, k], vid[i, j - 1, k]], 1)
    fl = ~ins[i, j, k]
    q[fl] = q[fl][:, ::-1]
    faces.append(q)
    # y edges
    e = ins[1:-1, :-1, 1:-1] != ins[1:-1, 1:, 1:-1]
    i, j, k = np.nonzero(e)
    i += 1
    k += 1
    q = np.stack([vid[i - 1, j, k - 1], vid[i - 1, j, k], vid[i, j, k], vid[i, j, k - 1]], 1)
    fl = ~ins[i, j, k]
    q[fl] = q[fl][:, ::-1]
    faces.append(q)
    # z edges
    e = ins[1:-1, 1:-1, :-1] != ins[1:-1, 1:-1, 1:]
    i, j, k = np.nonzero(e)
    i += 1
    j += 1
    q = np.stack([vid[i - 1, j - 1, k], vid[i, j - 1, k], vid[i, j, k], vid[i - 1, j, k]], 1)
    fl = ~ins[i, j, k]
    q[fl] = q[fl][:, ::-1]
    faces.append(q)
    F = np.concatenate(faces, 0)
    # light smoothing: pull each vertex toward its neighbours (keeps it in its cell)
    for _ in range(smooth_iters):
        nb = np.zeros_like(verts)
        deg = np.zeros(len(verts), np.float32)
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
            np.add.at(nb, F[:, a], verts[F[:, b]])
            np.add.at(deg, F[:, a], 1.0)
        nb /= np.maximum(deg, 1)[:, None]
        verts = verts * 0.5 + nb * 0.5
    # keep the stock limit exact
    verts[:, 0] = np.clip(verts[:, 0], 0, G.W)
    verts[:, 1] = np.clip(verts[:, 1], 0, G.H)
    verts[:, 2] = np.clip(verts[:, 2], -G.T, 0)
    return verts.astype(np.float64), F.astype(np.int64)


# --------------------------------------------------------------------------
# pipeline with stage cache
# --------------------------------------------------------------------------
STAGE_KEYS = {
    "terrain": ["W", "H", "T", "res", "base", "scale", "wall", "seed",
                "terRelief", "terSize", "terOct", "terWarp", "terRidge", "terPow",
                "macRelief", "macSize", "macWarp", "macRidge", "macDune", "macWind",
                "macTex", "macSeed",
                "lowGap", "lowSquash", "sinkAmt", "sinkFocus", "cutSmooth", "cutOut",
                "zoneSize", "zoneCover", "zoneEdge", "zoneTerrain"],
    "field": ["strDepth", "strThick", "strCap", "strVar", "strWarp", "strDip",
              "strCalm", "fluDepth", "fluSpace", "fluSharp", "fluSlope"],
    "caves": ["cavAmt", "cavSize", "cavLevels", "cavShrink", "cavRadius", "cavMouth",
                "cavStretch", "cavCluster", "cavStrata", "cavRim", "cavRough"],
    "honeycomb": ["hcAmt", "hcSize", "hcLevels", "hcShrink", "hcWall", "hcDepth",
                  "hcRound", "hcPinch", "hcStretch", "hcCluster", "hcStrata"],
    "melt": ["sagLen", "sagDrips", "dripSize", "melt"],
    "clip": ["clean"],
    "mesh": [],
}
STAGE_ORDER = ["terrain", "field", "caves", "honeycomb", "melt", "clip"]


class Pending(Exception):
    """raised inside generate() when the stage budget is used up"""


class Cancelled(Exception):
    """raised inside a stage when generate(cancel=...) says stop"""


_CANCEL = [None]


def _poll():
    c = _CANCEL[0]
    if c is not None and c():
        raise Cancelled()


def generate(raw=None, cache=None, progress=None, budget=None, cancel=None):
    """Run the pipeline. Finished stages are kept in `cache` (a dict), so
    changing a late slider only reruns the stages after it.

    progress(name, i, n)  called before each stage that has to compute; it may
                          raise to abort (the finished stages stay cached)
    cancel()              polled inside the long stages; True raises Cancelled
    budget                max number of stages to compute in this call
                          (Grasshopper runs one stage per solution so Rhino
                          stays responsive). When it runs out, returns
                          dict(pending=True, done=i, total=n, next=name).
    Otherwise returns dict(verts, faces, rho, grid, params, report, timings)."""
    P = complete_params(raw)
    if cache is None:
        cache = {}
    G = Grid(P)
    tm = {}
    key = ()
    names = STAGE_ORDER + ["mesh"]
    left = [budget]
    _CANCEL[0] = cancel

    def stage(name, fn):
        nonlocal key
        key = key + tuple(P[k] for k in STAGE_KEYS.get(name, []))
        hit = cache.get(name)
        if hit is not None and hit[0] == key:
            tm[name] = 0.0
            return hit[1]
        i = names.index(name)
        if left[0] is not None:
            if left[0] <= 0:
                raise Pending(i, name)
            left[0] -= 1
        if progress is not None:
            progress(name, i, len(names))
        t0 = time.time()
        val = fn()
        tm[name] = time.time() - t0
        cache[name] = (key, val)
        return val

    try:
        Hf, zone, cut = stage("terrain", lambda: stage_terrain(P, G))
        rho, soft = stage("field", lambda: stage_field(P, G, Hf, zone))
        rho, n_pockets = stage("caves", lambda: stage_caves(P, G, rho, soft, zone))
        rho = stage("honeycomb", lambda: stage_honeycomb(P, G, rho, soft, zone))
        rho = stage("melt", lambda: stage_melt(P, G, rho, zone))
        rho, islands = stage("clip", lambda: stage_clip(P, G, rho, cut))
        verts, faces, under = stage("mesh", lambda: surface_nets(rho, G) + (undercut_share(rho > 0),))
    except Pending as e:
        return dict(pending=True, done=e.args[0], total=len(names), next=e.args[1])
    lines = [
        "%s   stock %.1f x %.1f x %.2f in   %s" % (VERSION, G.W, G.H, G.T,
                                                 "wall (down = -Y)" if G.wall else "flat (down = -Z)"),
        "grid %d x %d x %d   voxel %.3f in   mesh %d verts %d quads" % (
            G.nx, G.ny, G.nz, G.res, len(verts), len(faces)),
        "pockets %d   foam kept %.0f %%   undercut columns %.1f %%   crumb voxels removed %d" % (
            n_pockets, 100.0 * float((rho > 0).mean()), 100.0 * under, islands),
        "time  " + "  ".join("%s %.1fs" % (k, v) for k, v in tm.items()),
    ]
    return dict(pending=False, verts=verts, faces=faces, rho=rho, grid=G, params=P,
                report="\n".join(lines), timings=tm)


def undercut_share(solid):
    """share of (x, y) columns where air sits under foam (seen from +Z)"""
    # top-down: a column is undercut if it has air below its highest foam voxel
    # that is not open to the top
    filled_from_top = np.maximum.accumulate(solid[:, :, ::-1], axis=2)[:, :, ::-1]
    hidden = filled_from_top & ~solid
    return float(hidden.any(axis=2).mean())


# ==========================================================================
# GRASSHOPPER GLUE
# ==========================================================================
try:
    ghenv  # noqa: F821
    IN_GH = True
except NameError:
    IN_GH = False

GROUP_COLOURS = {
    "RUN": (120, 220, 120),
    "STOCK": (255, 120, 110), "TERRAIN": (150, 190, 255), "STRATA": (150, 220, 160),
    "FLUTES": (255, 210, 120), "CAVES": (255, 170, 60), "HONEYCOMB": (240, 140, 120), "MELT": (200, 170, 240),
    "ZONES": (255, 235, 160), "OUTPUT": (200, 200, 200),
    "MACRO": (120, 170, 240), "BOTTOM": (190, 150, 110),
}


def _gh_main():
    import System
    import Rhino.Geometry as rg
    import scriptcontext as sc
    import Grasshopper as gh
    from Grasshopper.Kernel.Special import GH_NumberSlider, GH_BooleanToggle, GH_Group
    from Grasshopper.GUI.Base import GH_SliderAccuracy

    comp = ghenv.Component  # noqa: F821
    store = sc.sticky
    pending = store.setdefault("rock_field_pending", set())
    inp = comp.Params.Input[0]

    def nick(o):
        return (o.NickName or "").strip()

    def build_panel(doc):
        pending.discard(str(comp.InstanceGuid))
        groups = []
        for p in PARAMS:
            if p[0] not in groups:
                groups.append(p[0])
        COLW, ROWH, COLMAX = 340, 24, 26
        cols = [[]]
        used = 0
        for g in groups:
            cnt = 2 + sum(1 for p in PARAMS if p[0] == g)
            if used + cnt > COLMAX and cols[-1]:
                cols.append([])
                used = 0
            cols[-1].append(g)
            used += cnt
        piv = comp.Attributes.Pivot
        x0 = piv.X - 160.0 - COLW * len(cols)
        y_top = piv.Y - 0.5 * ROWH * COLMAX
        for ci, col in enumerate(cols):
            y = y_top
            for g in col:
                made = []
                y += ROWH
                for (grp_, name, d, lo, hi, dec, desc) in PARAMS:
                    if grp_ != g:
                        continue
                    if dec == -1:
                        o = GH_BooleanToggle()
                        o.CreateAttributes()
                        o.Value = bool(d > 0.5)
                    else:
                        o = GH_NumberSlider()
                        o.CreateAttributes()
                        o.Slider.Type = GH_SliderAccuracy.Integer if dec == 0 else GH_SliderAccuracy.Float
                        if dec > 0:
                            o.Slider.DecimalPlaces = dec
                        o.Slider.Maximum = System.Decimal(1e6)
                        o.Slider.Minimum = System.Decimal(float(lo))
                        o.Slider.Maximum = System.Decimal(float(hi))
                        o.SetSliderValue(System.Decimal(float(d)))
                    o.NickName = name
                    o.Description = desc
                    o.Attributes.Pivot = System.Drawing.PointF(float(x0 + ci * COLW), float(y))
                    if dec != -1:
                        try:
                            o.Attributes.Bounds = System.Drawing.RectangleF(
                                float(x0 + ci * COLW), float(y), float(COLW - 70), 20.0)
                        except Exception:
                            pass
                    doc.AddObject(o, False)
                    inp.AddSource(o)
                    made.append(o)
                    y += ROWH
                y += ROWH
                grp = GH_Group()
                grp.CreateAttributes()
                grp.NickName = g
                r, gg, b = GROUP_COLOURS.get(g, (200, 200, 200))
                grp.Colour = System.Drawing.Color.FromArgb(110, r, gg, b)
                doc.AddObject(grp, False)
                for o in made:
                    grp.AddObject(o.InstanceGuid)
                grp.ExpireCaches()
        try:
            inp.WireDisplay = gh.Kernel.GH_ParamWireDisplay.faint
        except Exception:
            pass
        comp.Params.OnParametersChanged()
        comp.ExpireSolution(False)

    known = [s for s in inp.Sources if nick(s) in SPEC or nick(s) == "settings"]
    if not known:
        doc = comp.OnPingDocument()
        gid = str(comp.InstanceGuid)
        if doc is not None and gid not in pending:
            pending.add(gid)
            doc.ScheduleSolution(5, gh.Kernel.GH_Document.GH_ScheduleDelegate(build_panel))
        comp.Message = "building sliders..."
        return None, None, "building sliders... then switch 'run' on"

    # ---- read the sliders by name; a text panel named 'settings' holding the
    #      JSON copied from the preview page overrides them
    raw = {}
    unknown = []
    settings = None
    for s in inp.Sources:
        nm = nick(s)
        try:
            items = [str(it).strip() for it in s.VolatileData.AllData(True)]
        except Exception:
            items = []
        if not items:
            continue
        if nm == "settings":
            settings = "\n".join(items)
            continue
        t = items[0]
        try:
            val = (1.0 if t.lower() == "true" else 0.0) if t.lower() in ("true", "false") else float(t)
        except ValueError:
            continue
        if nm in SPEC:
            raw[nm] = val
        elif nm:
            unknown.append(nm)
    if settings:
        import json
        txt = settings.strip()
        if not txt.startswith("{") and txt.lower().endswith(".json"):
            with open(txt) as f:
                txt = f.read()
        for k, v in json.loads(txt).items():
            if k in SPEC and k != "run":
                raw[k] = v

    gid = str(comp.InstanceGuid)
    last = store.get("rock_field_last_" + gid)
    if raw.get("run", 0) < 0.5:
        comp.Message = "run is off"
        if last:
            return last[0], last[1], "run is off (showing the last result)\n" + last[2]
        return None, None, "run is off: set the sliders, then switch 'run' on"

    # ---- one stage per solution: Rhino redraws between stages
    cache = store.setdefault("rock_field_cache_" + gid, {})
    out = generate(raw, cache, budget=1)
    if out["pending"]:
        comp.Message = "stage %d/%d  %s..." % (out["done"] + 1, out["total"], out["next"])

        def again(doc):
            comp.ExpireSolution(False)
        doc = comp.OnPingDocument()
        if doc is not None:
            doc.ScheduleSolution(1, gh.Kernel.GH_Document.GH_ScheduleDelegate(again))
        if last:
            return last[0], last[1], "computing %s ..." % out["next"]
        return None, None, "computing %s ..." % out["next"]

    t0 = time.time()
    m = rhino_mesh(out["verts"], out["faces"])
    t_rh = time.time() - t0
    P = out["params"]
    box = None
    if P["showBox"]:
        bx = rg.Box(rg.Plane.WorldXY, rg.Interval(0, P["W"]), rg.Interval(0, P["H"]),
                    rg.Interval(-P["T"], 0))
        box = list(bx.ToBrep().DuplicateEdgeCurves())
    rep = out["report"] + "   rhino mesh %.1fs" % t_rh
    if unknown:
        rep += "\nignored (name not in table): " + ", ".join(unknown)
    comp.Message = "%dx%dx%d | %d verts" % (out["grid"].nx, out["grid"].ny, out["grid"].nz,
                                            len(out["verts"]))
    store["rock_field_last_" + gid] = (m, box, rep)
    return m, box, rep


def rhino_mesh(V, F):
    """numpy -> Rhino mesh. Copies the raw memory into Point3f / MeshFace
    arrays in one go (a Python loop over 500k vertices takes long enough
    to look like a crash). Falls back to the loop if that fails."""
    import Rhino.Geometry as rg
    m = rg.Mesh()
    try:
        import clr
        import ctypes
        import System
        from System.Runtime.InteropServices import GCHandle, GCHandleType
        V = np.ascontiguousarray(V, np.float32)
        F = np.ascontiguousarray(F, np.int32)
        pts = System.Array.CreateInstance(clr.GetClrType(rg.Point3f), len(V))
        fcs = System.Array.CreateInstance(clr.GetClrType(rg.MeshFace), len(F))
        for arr, src in ((pts, V), (fcs, F)):
            h = GCHandle.Alloc(arr, GCHandleType.Pinned)
            try:
                ctypes.memmove(int(h.AddrOfPinnedObject().ToInt64()), src.ctypes.data, src.nbytes)
            finally:
                h.Free()
        m.Vertices.AddVertices(pts)
        m.Faces.AddFaces(fcs)
    except Exception:
        m = rg.Mesh()
        for x, y, z in V.tolist():
            m.Vertices.Add(x, y, z)
        for a, b, c, d in F.tolist():
            m.Faces.AddFace(a, b, c, d)
    m.Normals.ComputeNormals()
    m.Compact()
    return m


mesh = None
box = None
info = None
if IN_GH:
    try:
        mesh, box, info = _gh_main()
    except Exception:
        import traceback
        info = traceback.format_exc()
        try:
            ghenv.Component.Message = "error, see info"  # noqa: F821
        except Exception:
            pass


# ==========================================================================
# command line (testing without Rhino)
# ==========================================================================
if __name__ == "__main__" and not IN_GH:
    import sys
    kw = {}
    npz = None
    argv = sys.argv[1:]
    q = 0
    while q < len(argv):
        a_ = argv[q]
        if a_ == "--npz" and q + 1 < len(argv):
            npz = argv[q + 1]
            q += 2
            continue
        if "=" in a_:
            k_, v_ = a_.split("=", 1)
            kw[k_] = float(v_)
        q += 1
    out_ = generate(kw)
    print(out_["report"])
    if npz:
        np.savez_compressed(npz, verts=out_["verts"].astype(np.float32),
                            faces=out_["faces"].astype(np.int32),
                            box=np.array([out_["grid"].W, out_["grid"].H, out_["grid"].T]))
        print("wrote " + npz)
