# -*- coding: utf-8 -*-
"""
DESERT RING  -  customer-facing ring generator, second design (site name "Dunes")
==================================================================================
Same website API as rock_ring.py:  CONTROLS, SEEDS, RING_SIZE, VERSION,
map_controls(), build_ring(cache=..., **controls) -> (out, info), _LRU.
numpy only (no scipy, no numpy.random). Runs on CPython; on PyPy only if
numpy is installed there.

FORM
  Only dunes. One sand surface wrapped around the finger: a dense dune
  texture (ridged noise, sharp crest lines over broad smooth flats) riding a
  large rolling landform, on a band that is heavy at the top and quiet at the
  bottom. A melt softens everything at the end. No caves, no erosion, no lace.

GEOMETRY
  A 3D field on a cylindrical grid: around the ring (theta, periodic), across
  the band (y = finger axis) and outward from the bore (s = r - inner radius).
  rho > 0 is metal; surface nets turn rho = 0 into a closed quad mesh.
  The base section is a superellipse dome. The dune relief is a displacement
  along rays from the bore centre line, sampled at the base surface point, so
  it wraps over the band edges like a skin and is constant along each ray.
  Relief follows the band (as Rock): 100 % at the top, 45 % at the sides,
  30 % at the bottom, and fades to 0 over the last mm before the bore edges.
  Lows land softly on a protected core (smooth union, no crease).
  The bore is an exact cylinder. Axes as rock_ring: ring in XZ, finger Y, top +Z.

  control   0 ...................................... 100
  scale     fine texture (1.5 mm) ..................  dunes are the form (18 mm)
  height    shallow ................................  deep  (relative to the scale)
  crest     round soft swells ......................  knife crests over broad flats
            (ridge mix and valley power together)
  swell     even band ..............................  big rolling mass, dunes
            strongest on the highs, calmer in the lows
  melt      crisp ..................................  molten (global softening, last)

  seeds (0 = studio look; the site re-roll sends seed + 1)
  scale_seed, height_seed, crest_seed  the dune pattern (combined)
  swell_seed                           the big landform
  melt_seed                            the flow (light warp) field

LOST WAX (built in, after every other step)
  * protected core band (never carved): wall >= core_t, width >= core_w
  * metal thinner than min_feat is removed (it would not fill)
  * air gaps narrower than min_gap are closed (investment would break)
  * sealed internal voids are filled, floating pieces removed

Run outside the site for testing:
  python desert_ring.py scale=30 crest=80 --stl out.stl
"""

import math
import time

import numpy as np

VERSION = "desert_ring 0.2"
TWO_PI = 2.0 * math.pi
DENS_SILVER, DENS_14K, DENS_18K = 10.36, 13.07, 15.58   # g/cm3

CONTROLS = ("scale", "height", "crest", "swell", "melt")
SEEDS = tuple(c + "_seed" for c in CONTROLS)
SEED_MAX = 99999
RING_SIZE = dict(name="ring_size", label="Size (US)", default=8.5, min=3.0, max=16.0, step=0.25)
REF_ID = 11.63 + 0.8128 * 8.5
QUALITY_RES = {0: 0.17, 1: 0.13, 2: 0.08}      # voxel size (mm): preview, standard, export

# ==========================================================================
# helpers
# ==========================================================================
def clamp(x, a, b):
    return a if x < a else (b if x > b else x)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smin(a, b, k):
    if k <= 0.0:
        return np.minimum(a, b)
    h = np.clip(k - np.abs(a - b), 0.0, None) / k
    return np.minimum(a, b) - h * h * k * 0.25


def smax(a, b, k):
    return -smin(-a, -b, k)


class _Rng(object):
    """deterministic random numbers without numpy.random (splitmix64)"""

    def __init__(self, seed):
        self.s = np.uint64(int(seed) & 0xFFFFFFFFFFFF)
        self.n = 0

    def _u64(self, count):
        with np.errstate(over="ignore"):
            z = np.arange(self.n, self.n + count, dtype=np.uint64) + self.s * np.uint64(0x9E3779B97F4A7C15)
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

    def permutation(self, n):
        return np.argsort(self.rand(n), kind="stable")


def _rng(*keys):
    s = 0x9E3779B1
    for k in keys:
        s = (s * 1000003 + int(k) * 7919 + 12345) & 0x7FFFFFFF
    return _Rng(s)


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
        for o in range(int(octaves)):
            s = s + a * self.noise(x * f + o * 17.31, y * f - o * 9.73, z * f + o * 5.17)
            n += a
            a *= gain
            f *= lac
        return s / n


# --------------------------------------------------------------------------
# periodic-in-axis-0 image toolkit (axis 0 = around the ring)
# --------------------------------------------------------------------------
def _pad_wrap0(a, n0, n_other, fill_other):
    """wrap axis 0 by n0, constant fill on the other axes by n_other"""
    a = np.concatenate([a[-n0:], a, a[:n0]], 0) if n0 > 0 else a
    if n_other > 0:
        pad = [(0, 0)] + [(n_other, n_other)] * (a.ndim - 1)
        a = np.pad(a, pad, mode="constant", constant_values=fill_other)
    return a


def gaussian(a, sig):
    """separable gaussian, wrap on axis 0, edge on the others; sig in voxels"""
    a = np.asarray(a, np.float32)
    for ax, sg in enumerate(sig):
        if sg <= 0.05:
            continue
        r = int(math.ceil(3.0 * sg))
        k = np.exp(-0.5 * (np.arange(-r, r + 1) / sg) ** 2).astype(np.float32)
        k /= k.sum()
        pad = [(0, 0)] * a.ndim
        pad[ax] = (r, r)
        p = np.pad(a, pad, mode="wrap" if ax == 0 else "edge")
        out = np.zeros_like(a)
        n = a.shape[ax]
        for t, w in enumerate(k):
            sl = [slice(None)] * a.ndim
            sl[ax] = slice(t, t + n)
            out += w * p[tuple(sl)]
        a = out
    return a


def edt_capped(mask, sp, cap):
    """distance from True voxels to the nearest False one, exact up to cap.
    Axis 0 wraps. sp = voxel spacing per axis (mm)."""
    big = np.float32(cap * cap * 4.0 + 1.0)
    g = np.where(mask, big, np.float32(0.0)).astype(np.float32)
    for ax, s in enumerate(sp):
        K = int(math.ceil(cap / s)) + 1
        n = g.shape[ax]
        if ax == 0:
            src = np.concatenate([g[-K:], g, g[:K]], 0)
            out = g.copy()
            for d in range(1, K + 1):
                add = np.float32((d * s) ** 2)
                np.minimum(out, src[K + d:K + d + n] + add, out=out)
                np.minimum(out, src[K - d:K - d + n] + add, out=out)
            g = out
            continue
        src = g.copy()
        for d in range(1, min(K, n)):
            add = np.float32((d * s) ** 2)
            a = [slice(None)] * g.ndim
            b = [slice(None)] * g.ndim
            a[ax] = slice(d, None)
            b[ax] = slice(0, n - d)
            np.minimum(g[tuple(a)], src[tuple(b)] + add, out=g[tuple(a)])
            a[ax] = slice(0, n - d)
            b[ax] = slice(d, None)
            np.minimum(g[tuple(a)], src[tuple(b)] + add, out=g[tuple(a)])
    return np.minimum(np.sqrt(g), np.float32(cap))


def _dilate6(m):
    o = m | np.roll(m, 1, 0) | np.roll(m, -1, 0)
    o[:, 1:] |= m[:, :-1]
    o[:, :-1] |= m[:, 1:]
    o[:, :, 1:] |= m[:, :, :-1]
    o[:, :, :-1] |= m[:, :, 1:]
    return o


def connected_to(solid, seed):
    """voxels of solid reachable from seed (6-connected, axis 0 wraps)"""
    reach = seed & solid
    last = -1
    for _ in range(5000):
        for _k in range(8):
            reach = _dilate6(reach) & solid
        c = int(reach.sum())
        if c == last:
            break
        last = c
    return reach


# ==========================================================================
# the grid
# ==========================================================================
class Grid(object):
    """cylindrical voxels: axis 0 theta (periodic), 1 y (finger axis), 2 s = r - R_in"""

    def __init__(self, R_in, s_max, y_half, res):
        self.R_in = R_in
        self.res = res
        r_out = R_in + s_max
        # arc spacing <= res everywhere (outer radius is the widest)
        self.nt = max(96, int(math.ceil(TWO_PI * r_out / res / 4.0)) * 4)
        self.dth = TWO_PI / self.nt
        self.ny = int(math.ceil(2.0 * y_half / res)) + 1
        self.y = np.linspace(-y_half, y_half, self.ny).astype(np.float32)
        self.dy = 2.0 * y_half / (self.ny - 1)
        self.s0 = -0.4                                 # a little air inside the bore
        self.ns = int(math.ceil((s_max - self.s0) / res)) + 1
        self.s = (self.s0 + np.arange(self.ns) * res).astype(np.float32)
        self.ds = res
        self.th = (np.arange(self.nt) * self.dth).astype(np.float32)
        self.shape = (self.nt, self.ny, self.ns)
        self.R_mid = R_in + 0.5 * s_max
        # spacing used for distances (arc at mid radius)
        self.sp = (self.R_mid * self.dth, self.dy, self.ds)

    def T(self):
        return self.th[:, None, None]

    def Y(self):
        return self.y[None, :, None]

    def S(self):
        return self.s[None, None, :]




# ==========================================================================
# STAGE 1  band: profile, the dune field, the dome with relief, the core
# ==========================================================================
NPSI = 121                                           # samples around the section, bore edge to bore edge


def profile(P, G):
    """per-theta wall T, width W and relief share (as Rock: 1 top, 0.45 sides, 0.3 bottom)"""
    th = G.th.astype(np.float64)
    u = np.cos(th - 0.5 * math.pi)                       # 1 top, -1 bottom
    a = np.clip(u, 0, 1) ** P["top_focus"]
    b = np.clip(-u, 0, 1) ** 1.2
    T = P["wall_side"] + (P["wall_top"] - P["wall_side"]) * a + (P["wall_bottom"] - P["wall_side"]) * b
    W = P["width_side"] + (P["width_top"] - P["width_side"]) * a + (P["width_bottom"] - P["width_side"]) * b
    sr, br = P["side_relief"], P["bottom_relief"]
    calm = np.where(u >= 0, sr + (1.0 - sr) * a, sr + (br - sr) * b)
    top = ((1.0 + u) * 0.5) ** P["crest_focus"]         # 1 at the top, 0 at the bottom, smooth
    return T, W, calm, top


def _ray_radius(a, t, c, s, p):
    """distance from the section centre (bore centre line) to the superellipse dome
    along a ray with direction cos c, sin s"""
    return 1.0 / ((np.abs(c) / a) ** p + (np.abs(s) / t) ** p + 1e-12) ** (1.0 / p)


def _fbm(nz, x, y, z, octaves, gain=0.5, lac=2.03):
    """fbm with a fractional last octave, so octaves can change smoothly with scale"""
    s = 0.0
    n = 0.0
    a = 1.0
    f = 1.0
    o = 0
    while o < octaves:
        w = min(1.0, octaves - o)
        s = s + a * w * nz.noise(x * f + o * 17.31, y * f - o * 9.73, z * f + o * 5.17)
        n += a * w
        a *= gain
        f *= lac
        o += 1
    return s / max(n, 1e-6)


def _landform(nz, X, Y, Z, size, octaves, warp, ridge, pw, gain=0.5, stretch=1.0, cusp=2.0, wn=None):
    """terrain value 0 (low) .. 1 (high): fbm, mixed from round (smooth) to ridged
    (sharp crest lines), then a valley power: high = broad low flats, narrow crests"""
    s = 1.0 / max(size, 1e-3)
    x, y, z = X * s / stretch, Y * s, Z * s / stretch
    wn = wn or nz                                        # the flow field can have its own seed
    if warp > 0:
        wx = wn.fbm(x * 0.7 + 11.3, y * 0.7 + 3.1, z * 0.7 + 0.37, 3)
        wy = wn.fbm(x * 0.7 + 5.9, y * 0.7 + 41.2, z * 0.7 + 0.71, 3)
        wz = wn.fbm(x * 0.7 + 23.4, y * 0.7 + 7.7, z * 0.7 + 13.1, 3)
        x, y, z = x + warp * 1.4 * wx, y + warp * 1.4 * wy, z + warp * 1.4 * wz
    n = np.clip(_fbm(nz, x, y, z, octaves, gain) / 0.5, -1, 1)
    smooth = 0.5 + 0.5 * n
    ridged = (1.0 - np.abs(n)) ** cusp
    h = smooth * (1.0 - ridge) + ridged * ridge
    lo, hi = np.percentile(h, 0.5), np.percentile(h, 99.5)
    h = np.clip((h - lo) / max(hi - lo, 1e-6), 0, 1)
    return h ** pw


def dune_table(P, G, T, W, calm, top):
    """radial relief D (nt, NPSI) at the base surface points, around the section"""
    psi = np.linspace(0.0, math.pi, NPSI)
    c, s = np.cos(psi)[None, :], np.sin(psi)[None, :]
    rs = _ray_radius(0.5 * W[:, None], T[:, None], c, s, P["dome_p"])
    ys, ss = rs * c, rs * s                              # base surface point (y, s)
    th = G.th[:, None].astype(np.float64)
    R = G.R_in + ss
    X, Y, Z = R * np.cos(th), ys, R * np.sin(th)
    tex = Perlin(P["dune_seed"])
    # crest lines belong to the top: down the sides the ridge mix and the valley power
    # fade, so the narrow lower band carries only the smooth swell (no ribs across it)
    ridge = P["dune_ridge"] * top[:, None]
    pw = 1.0 + (P["dune_pow"] - 1.0) * top[:, None]
    h = _landform(tex, X, Y, Z, P["dune_size"], P["dune_oct"], P["dune_warp"],
                  ridge, pw, gain=P["dune_gain"], stretch=P["dune_stretch"], cusp=P["dune_cusp"], wn=Perlin(P["warp_seed"]))
    rel = P["dune_amp"] * (h - P["dune_level"])
    if P["swell_amp"] > 0:
        mac = Perlin(P["swell_seed"])
        M = _landform(mac, X, Y, Z, P["swell_size"], 3, P["swell_warp"], P["swell_ridge"], 1.0, gain=0.45)
        rel = rel * np.clip(1.0 + P["swell_tex"] * (2.0 * M - 1.0), 0.1, 2.0)
        rel = rel + P["swell_amp"] * (M - P["swell_level"])
    # the bore edges stay calm: relief fades out over the last edge_ramp mm above the bore
    taper = smoothstep(0.1, 0.1 + P["edge_ramp"], ss)
    # the band sides stay calmer than the top, so the outline does not grow fins
    sd = P["side_calm"]
    taper = taper * (sd + (1.0 - sd) * smoothstep(0.15, 0.8, s))
    # mean spacing of the table (mm): around the ring, and along the section outline
    arc = np.sqrt(np.diff(ys, axis=1) ** 2 + np.diff(ss, axis=1) ** 2).sum(1)
    step = ((G.R_in + 0.5 * float(T.mean())) * G.dth, float(arc.mean()) / (NPSI - 1))
    rel = calm[:, None] * rel
    # soft ceiling on the outward relief: tall crests ease off, the ring stays wearable
    lim = P["relief_max"]
    rel = np.where(rel > 0, lim * np.tanh(rel / lim), rel)
    return rel.astype(np.float32), taper.astype(np.float32), step


def stage_dunes(P, G):
    """the dune field on the base surface: everything except the melt"""
    T, W, calm, top = profile(P, G)
    rel, taper, step = dune_table(P, G, T, W, calm, top)
    return dict(T=T, W=W, rel=rel, taper=taper, step=step)


def stage_band(P, G, F):
    """melt, then the solid: dome + relief, the core, the liner.
    Melt is one global softening of the relief on the surface (a gaussian of `melt` mm):
    crests round off, small dunes sink into the big ones, the band itself keeps its body."""
    T, W = F["T"], F["W"]
    m = P["melt"]
    D = gaussian(F["rel"], (m / F["step"][0], m / F["step"][1])) * F["taper"]
    yy = G.y[:, None].astype(np.float64)                  # (ny, 1)
    sp = np.maximum(G.s[None, :], 0.0).astype(np.float64)  # (1, ns)
    psi = np.arctan2(sp, yy)                               # (ny, ns) 0 .. pi
    r = np.hypot(yy, sp)
    fj = psi / math.pi * (NPSI - 1)
    j0 = np.clip(np.floor(fj).astype(np.int64), 0, NPSI - 2)
    f = (fj - j0).astype(np.float32)
    rs = _ray_radius(0.5 * W[:, None, None], T[:, None, None], np.cos(psi)[None], np.sin(psi)[None], P["dome_p"])
    base = (rs - r[None]).astype(np.float32)               # the plain dome, mm along the ray
    rr = (G.R_in + G.s)[None, None, :] * (G.s >= 0)[None, None, :]

    def solid(Dt):
        return base + Dt[:, j0] * (1.0 - f) + Dt[:, j0 + 1] * f   # (nt, ny, ns)

    def grams(rh):
        return float(((rh > 0) * rr).sum()) * G.dth * G.dy * G.ds / 1000.0 * DENS_SILVER

    # weight governor: over the budget, only the outward relief is scaled back
    # (lows, the band and the walls stay as designed)
    rho = solid(D)
    g = grams(rho)
    gov = 1.0
    if g > P["budget_g"]:
        g_low = grams(solid(np.minimum(D, 0.0)))
        gov = clamp((P["budget_g"] - g_low) / max(g - g_low, 1e-6), 0.2, 1.0)
        D = np.where(D > 0, D * gov, D).astype(np.float32)
        rho = solid(D)
    S = G.S()
    # rounded inner edges (comfort): the dome meets the bore with a soft fillet
    rho = smin(rho, S + 0.0 * rho, P["edge_round"])
    # protected core: thin band hugging the bore, always metal; lows land on it softly
    core_t = P["core_t"]
    core_h = 0.5 * P["core_w"]
    core = np.minimum(np.minimum(S, core_t - S), core_h - np.abs(G.Y()))
    core = smin(core, 0.5 * (core_h - np.abs(G.Y())) + 0.5 * (core_t - S), 0.2)
    core = np.broadcast_to(core, G.shape).astype(np.float32)
    rho = smax(rho, core, P["land_soft"])
    # inner liner: a smooth closed skin on the bore under the whole band
    half = 0.5 * W[:, None, None]
    lt = P["liner_t"]
    liner = np.minimum(np.minimum(S, lt - S), (half - np.abs(G.Y())) - 0.25)
    liner = np.broadcast_to(liner, G.shape).astype(np.float32)
    rho = np.maximum(rho, liner)
    return dict(rho=rho.astype(np.float32), core=core, liner=liner, D=D, T=T, W=W, gov=gov)


def stage_finish(P, G, rho, B):
    rho = gaussian(rho, (0.7, 0.7, 0.7))
    # nothing inside the bore
    rho = np.minimum(rho, G.S() + 0.0 * rho)
    ins = rho > 0
    # 1 metal thinner than min_feat: opening
    rf = 0.5 * P["min_feat"]
    if rf > 0.6 * G.res:
        er = edt_capped(ins, G.sp, rf + G.res) >= rf
        keep = edt_capped(~er, G.sp, rf + G.res) <= rf
        thin = ins & ~keep & ~(B["core"] > 0)
    else:
        thin = np.zeros_like(ins)
    # 2 air gaps narrower than min_gap: closing
    rg = 0.5 * P["min_gap"]
    if rg > 0.6 * G.res:
        air = ~ins
        er = edt_capped(air, G.sp, rg + G.res) >= rg
        keep = edt_capped(~er, G.sp, rg + G.res) <= rg
        slit = air & ~keep & (G.S() > 0.05)
    else:
        slit = np.zeros_like(ins)
    rho = rho.copy()
    rho[thin] = -0.5 * G.res
    rho[slit] = 0.5 * G.res
    ins = rho > 0
    # 3 sealed voids: air not connected to the outside or the bore
    air = ~ins
    seed = np.zeros_like(air)
    seed[:, 0, :] = seed[:, -1, :] = True
    seed[:, :, 0] = seed[:, :, -1] = True
    open_air = connected_to(air, seed)
    voids = air & ~open_air
    rho[voids] = 0.5 * G.res
    # 4 floating pieces: keep what is connected to the core
    ins = rho > 0
    main = connected_to(ins, B["core"] > 0)
    rho[ins & ~main] = -0.5 * G.res
    rho = gaussian(rho, (0.6, 0.6, 0.6))
    rho = np.maximum(rho, B["core"])
    rho = np.minimum(rho, G.S())
    return rho.astype(np.float32), dict(thin=int(thin.sum()), slits=int(slit.sum()),
                                        voids=int(voids.sum()), crumbs=int((ins & ~main).sum()))


# ==========================================================================
# surface nets on the periodic cylinder grid
# ==========================================================================
_CORNERS = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)]
_EDGES = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]


def surface_nets(rho, G, smooth_iters=1):
    nt = G.nt
    v = np.pad(rho, ((0, 0), (1, 1), (1, 1)), mode="constant", constant_values=-1.0)
    v = np.concatenate([v, v[:1]], 0)                        # wrap: slice nt = slice 0
    ins = v > 0
    s8 = ins.astype(np.int8)
    shp = (nt, v.shape[1] - 1, v.shape[2] - 1)
    cnt = np.zeros(shp, np.int8)
    for (a, b, c) in _CORNERS:
        cnt += s8[a:a + shp[0], b:b + shp[1], c:c + shp[2]]
    act = (cnt > 0) & (cnt < 8)
    I, J, K = np.nonzero(act)
    na = len(I)
    vid = np.full(shp, -1, np.int64)
    vid[I, J, K] = np.arange(na)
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
    loc = acc / np.maximum(num, 1)[:, None]
    fi = I + loc[:, 0]
    fj = J + loc[:, 1] - 1.0
    fk = K + loc[:, 2] - 1.0
    faces = []
    # theta edges: (i, j, k) -> (i+1, j, k); cells around: (i, j-1..j, k-1..k)
    e = ins[:-1, 1:-1, 1:-1] != ins[1:, 1:-1, 1:-1]
    i, j, k = np.nonzero(e)
    j += 1
    k += 1
    q = np.stack([vid[i, j - 1, k - 1], vid[i, j, k - 1], vid[i, j, k], vid[i, j - 1, k]], 1)
    fl = ~ins[i, j, k]
    q[fl] = q[fl][:, ::-1]
    faces.append(q)
    # y edges at i in [0, nt): cells (i-1..i, j, k-1..k), i-1 wraps
    e = ins[:nt, :-1, 1:-1] != ins[:nt, 1:, 1:-1]
    i, j, k = np.nonzero(e)
    k += 1
    im = (i - 1) % nt
    q = np.stack([vid[im, j, k - 1], vid[im, j, k], vid[i, j, k], vid[i, j, k - 1]], 1)
    fl = ~ins[i, j, k]
    q[fl] = q[fl][:, ::-1]
    faces.append(q)
    # s edges: cells (i-1..i, j-1..j, k)
    e = ins[:nt, 1:-1, :-1] != ins[:nt, 1:-1, 1:]
    i, j, k = np.nonzero(e)
    j += 1
    im = (i - 1) % nt
    q = np.stack([vid[im, j - 1, k], vid[i, j - 1, k], vid[i, j, k], vid[im, j, k]], 1)
    fl = ~ins[i, j, k]
    q[fl] = q[fl][:, ::-1]
    faces.append(q)
    F = np.concatenate(faces, 0)
    F = F[(F >= 0).all(1)]
    # cylinder -> world (ring in XZ, finger along Y, top +Z)
    th = fi * G.dth
    yy = G.y[0] + fj * G.dy
    rr = G.R_in + G.s[0] + fk * G.ds
    V = np.stack([rr * np.cos(th), yy, rr * np.sin(th)], 1).astype(np.float64)
    for _ in range(smooth_iters):
        nb = np.zeros_like(V)
        deg = np.zeros(len(V))
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
            np.add.at(nb, F[:, a], V[F[:, b]])
            np.add.at(deg, F[:, a], 1.0)
        nb /= np.maximum(deg, 1)[:, None]
        Vs = V * 0.5 + nb * 0.5
        # the bore stays an exact cylinder
        on_bore = np.abs(rr - G.R_in) < 0.6 * G.res
        rs = np.sqrt(Vs[:, 0] ** 2 + Vs[:, 2] ** 2)
        Vs[on_bore, 0] *= G.R_in / rs[on_bore]
        Vs[on_bore, 2] *= G.R_in / rs[on_bore]
        V = Vs
    # orientation: outward normals give a positive volume
    if signed_volume(V, F) < 0:
        F = F[:, ::-1]
    return V, F


def signed_volume(V, F):
    vol = 0.0
    for tri in ((0, 1, 2), (0, 2, 3)):
        a, b, c = V[F[:, tri[0]]], V[F[:, tri[1]]], V[F[:, tri[2]]]
        vol += float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())
    return vol / 6.0


# ==========================================================================
# pipeline


# ==========================================================================
# pipeline
# ==========================================================================
STAGE_KEYS = {
    "dunes": ["ring_size", "res", "wall_bottom", "wall_side", "wall_top", "width_bottom", "width_side",
             "width_top", "top_focus", "side_relief", "bottom_relief", "dome_p", "edge_round", "edge_ramp",
             "core_t", "core_w", "liner_t", "land_soft",
             "side_calm", "crest_focus", "relief_max", "dune_cusp", "dune_size", "dune_oct", "dune_gain", "dune_warp", "dune_ridge", "dune_pow", "dune_stretch", "dune_amp",
             "dune_level", "dune_seed", "warp_seed", "swell_amp", "swell_size", "swell_warp", "swell_ridge",
             "swell_tex", "swell_level", "swell_seed"],
    "band": ["melt", "budget_g"],
    "finish": ["min_feat", "min_gap"],
    "mesh": [],
}


def relief_bounds(P):
    """largest outward relief (mm) the field can add: sizes the grid"""
    up = P["dune_amp"] * (1.0 - P["dune_level"]) * (1.0 + P["swell_tex"])
    return min(up + P["swell_amp"] * (1.0 - P["swell_level"]), P["relief_max"])


def generate(P, cache=None):
    if cache is None:
        cache = {}
    R_in = 0.5 * (11.63 + 0.8128 * P["ring_size"])
    up = relief_bounds(P)
    s_max = P["wall_top"] + up + 0.5
    y_half = 0.5 * P["width_top"] + 0.8 * up + 0.5
    G = Grid(R_in, s_max, y_half, P["res"])
    key = ()
    tm = {}

    def stage(name, fn):
        nonlocal key
        key = key + tuple(P[k] for k in STAGE_KEYS[name])
        hit = cache.get(name)
        if hit is not None and hit[0] == key:
            tm[name] = 0.0
            return hit[1]
        t0 = time.time()
        val = fn()
        tm[name] = time.time() - t0
        cache[name] = (key, val)
        return val

    Fd = stage("dunes", lambda: stage_dunes(P, G))
    B = stage("band", lambda: stage_band(P, G, Fd))
    rho, fixes = stage("finish", lambda: stage_finish(P, G, B["rho"], B))
    V, F = stage("mesh", lambda: surface_nets(rho, G))
    vol = signed_volume(V, F) / 1000.0                     # mm3 -> cm3
    # wall at the band centre, per theta: metal run outward from the bore
    jc = int(np.argmin(np.abs(G.y)))
    k_b = int(np.searchsorted(G.s, 0.0))
    col = rho[:, jc, k_b:] > 0
    run = np.where(col.all(1), col.shape[1], np.argmin(col, axis=1))
    walls = run * G.ds
    ins = rho > 0
    any_y = ins.any(axis=2)
    width = np.array([(G.y[r].max() - G.y[r].min()) if r.any() else 0.0 for r in any_y])
    return dict(verts=V, faces=F, volume=vol, inner_diameter=2 * R_in,
                min_wall=float(walls.min()), max_wall=float(G.s[np.nonzero(ins.any(axis=(0, 1)))[0][-1]]),
                width=(float(width.min()), float(width.max())), params=P, timings=tm, fixes=fixes,
                gov=B["gov"], grid=(G.nt, G.ny, G.ns))


# ==========================================================================
# WEBSITE LAYER  -  five 0-100 controls -> engine parameters
# ==========================================================================
FIXED = {
    "top_focus": 1.3, "dome_p": 2.3,
    "side_relief": 0.45, "bottom_relief": 0.30,   # relief share at the sides / bottom (as Rock)
    "edge_round": 0.45,                     # fillet where the dome meets the bore (mm)
    "core_t": 1.25, "core_w": 2.4,          # protected core (mm), never scaled down
    "land_soft": 0.5,                       # lows land on the core with a soft union (mm)
    "liner_t": 0.7,                         # closed inner skin under the band (mm)
    "dune_warp": 0.25, "swell_warp": 0.3,   # light flow only, never molten
    "dune_level": 0.18,                     # most of the surface sits near the base, crests rise
    "dune_stretch": 1.0, "dune_gain": 0.42, "dune_cusp": 2.0, "side_calm": 0.3, "crest_focus": 2.2,
    "swell_ridge": 0.2, "swell_level": 0.4,
    "min_feat": 0.55, "min_gap": 0.45,       # lost wax limits (mm), never scaled
}


def _num(v, default, lo, hi):
    try:
        f = float(v)
        if f != f:
            f = default
    except (TypeError, ValueError):
        f = default
    return clamp(f, lo, hi)


def map_controls(scale=50, height=50, crest=50, swell=50, melt=50, ring_size=8.5, quality=0,
                 scale_seed=0, height_seed=0, crest_seed=0, swell_seed=0, melt_seed=0):
    c = {"ring_size": round(_num(ring_size, 8.5, 3, 16), 2),
         "quality": int(round(_num(quality, 0, 0, 2)))}
    for name, v in zip(CONTROLS, (scale, height, crest, swell, melt)):
        c[name] = _num(v, 50, 0, 100)
    for name, v in zip(SEEDS, (scale_seed, height_seed, crest_seed, swell_seed, melt_seed)):
        c[name] = int(round(_num(v, 0, 0, SEED_MAX)))
    t = dict((k, c[k] / 100.0) for k in CONTROLS)
    P = dict(FIXED)
    P["ring_size"] = c["ring_size"]
    P["res"] = QUALITY_RES[c["quality"]]
    P["dune_seed"] = 11 + c["scale_seed"] * 7 + c["height_seed"] * 131 + c["crest_seed"] * 1031
    P["swell_seed"] = 29 + c["swell_seed"]
    P["warp_seed"] = 47 + c["melt_seed"]
    # ring size: walls and widths follow 60 % of the diameter change,
    # features follow it fully, lost-wax limits and the core never shrink
    k = (11.63 + 0.8128 * c["ring_size"]) / REF_ID
    kt = 1.0 + 0.6 * (k - 1.0)
    # base band (before relief): heavy top, quiet bottom
    P["wall_top"] = 2.3 * kt
    P["wall_side"] = 1.75 * kt
    P["wall_bottom"] = 1.55 * kt
    P["width_top"] = 6.2 * kt
    P["width_side"] = 3.6 * kt
    P["width_bottom"] = 2.8 * kt
    P["edge_ramp"] = 1.0 * kt
    P["relief_max"] = 2.3 * k                    # ceiling on outward relief (mm)
    P["budget_g"] = 8.0 * k * kt * kt             # silver 925 cap (8 g at US 8.5)
    # ---- 1 scale: dune size, fine texture -> the form itself. Detail levels follow
    # so the finest ripple never drops under ~0.5 mm.
    lam = 1.5 * 12.0 ** (t["scale"] ** 1.1)               # 1.5 .. 4.8 .. 18 mm
    P["dune_size"] = lam * k
    P["dune_oct"] = clamp(1.0 + math.log(lam / 1.0, 2.0), 2.0, 4.5)
    # ---- 2 height: relief relative to the dune size, soft-capped by the room on the band
    amp = (0.10 + 0.26 * t["height"]) * lam
    cap = 2.6
    P["dune_amp"] = cap * math.tanh(amp / cap) * k
    # ---- 3 crest: ridge mix and valley power together
    P["dune_ridge"] = 0.08 + 0.72 * t["crest"]
    P["dune_pow"] = 1.0 + 1.8 * t["crest"] ** 1.3
    # ---- 4 swell: the big landform the dunes ride on; dunes strongest on its highs
    P["swell_amp"] = 2.2 * t["swell"] * k
    P["swell_tex"] = 0.9 * t["swell"] ** 0.7
    P["swell_size"] = clamp(2.2 * lam, 12.0, 34.0) * k
    # ---- 5 melt: one global softening, last
    P["melt"] = t["melt"] ** 2 * min(0.25 + 0.12 * lam, 1.1) * k
    return P, c


def build_ring(scale=50, height=50, crest=50, swell=50, melt=50, ring_size=8.5, quality=0,
               scale_seed=0, height_seed=0, crest_seed=0, swell_seed=0, melt_seed=0, cache=None):
    """returns (engine output dict or None, info dict)"""
    t0 = time.time()
    P, used = map_controls(scale, height, crest, swell, melt, ring_size, quality,
                           scale_seed, height_seed, crest_seed, swell_seed, melt_seed)
    try:
        out = generate(P, cache)
    except Exception as e:      # never crash the endpoint
        import traceback
        traceback.print_exc()
        return None, {"ok": False, "error": "%s: %s" % (type(e).__name__, e),
                      "version": VERSION, "controls": used}
    vol = out["volume"]
    info = {
        "ok": True, "error": None, "version": VERSION,
        "ms": int((time.time() - t0) * 1000),
        "ring_size": used["ring_size"],
        "inner_diameter_mm": round(out["inner_diameter"], 3),
        "circumference_mm": round(math.pi * out["inner_diameter"], 2),
        "min_wall_mm": round(out["min_wall"], 3),
        "min_wall_floor_mm": P["core_t"],
        "band_width_mm": [round(out["width"][0], 2), round(out["width"][1], 2)],
        "max_wall_mm": round(out["max_wall"], 2),
        "volume_cm3": round(vol, 4),
        "weight_g": {"silver925": round(vol * DENS_SILVER, 2),
                     "gold14k": round(vol * DENS_14K, 2),
                     "gold18k": round(vol * DENS_18K, 2)},
        "vertices": len(out["verts"]), "faces": len(out["faces"]),
        "casting_fixes": out["fixes"],
        "governor": round(out["gov"], 3),
        "controls": used,
        "resolved": dict((k, round(v, 4) if isinstance(v, float) else v) for k, v in sorted(P.items())),
    }
    return out, info

class _LRU(object):
    def __init__(self, size=8):
        self.size = size
        self.keys = []
        self.vals = {}

    def get(self, key):
        if key in self.vals:
            self.keys.remove(key)
            self.keys.append(key)
            return self.vals[key]
        return None

    def put(self, key, val):
        if key in self.vals:
            self.keys.remove(key)
        self.keys.append(key)
        self.vals[key] = val
        while len(self.keys) > self.size:
            self.vals.pop(self.keys.pop(0), None)


def stl_bytes(out):
    """binary STL (mm), outward triangles"""
    import struct
    V = np.asarray(out["verts"], np.float32)
    F = np.asarray(out["faces"])
    tri = np.concatenate([F[:, [0, 1, 2]], F[:, [0, 2, 3]]], 0)
    p = V[tri]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n /= np.sqrt((n * n).sum(1))[:, None] + 1e-12
    rec = np.zeros(len(tri), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n
    rec["v"] = p
    return b"desert ring".ljust(80, b" ") + struct.pack("<I", len(tri)) + rec.tobytes()


if __name__ == "__main__":
    import sys
    import json
    kw = {}
    stl = None
    argv = sys.argv[1:]
    q = 0
    while q < len(argv):
        if argv[q] == "--stl" and q + 1 < len(argv):
            stl = argv[q + 1]
            q += 2
            continue
        if "=" in argv[q]:
            k_, v_ = argv[q].split("=", 1)
            kw[k_] = float(v_)
        q += 1
    out_, info_ = build_ring(**kw)
    print(json.dumps(dict((k_, v_) for k_, v_ in info_.items() if k_ != "resolved"), indent=1))
    if out_ is not None:
        print("timings", dict((k_, round(v_, 2)) for k_, v_ in out_["timings"].items()), "grid", out_["grid"])
    if stl and out_ is not None:
        with open(stl, "wb") as f_:
            f_.write(stl_bytes(out_))
        print("wrote " + stl)
