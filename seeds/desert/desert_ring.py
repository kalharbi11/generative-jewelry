# -*- coding: utf-8 -*-
"""
DESERT RING  -  customer-facing ring generator, second design ("Desert")
=========================================================================
Same website API as rock_ring.py:  CONTROLS, SEEDS, RING_SIZE, VERSION,
map_controls(), build_ring(cache=..., **controls) -> (out, info), _LRU.
numpy only (no scipy, no numpy.random). Runs on CPython; on PyPy only if
numpy is installed there.

FORM
  A wind-and-heat landscape wrapped around the finger: warped, ridged dunes
  on a heavy top that thin out down the sides, a molten skin, caves and
  honeycomb eaten into the top, and a light, strand-like lace on the lower
  sides and bottom.

GEOMETRY
  The ring is built as a 3D field on a cylindrical grid: around the ring
  (theta, periodic), across the band (y = finger axis) and outward from the
  bore (s = r - inner radius). rho > 0 is metal. Surface nets turn rho = 0
  into a closed quad mesh. The bore is an exact cylinder.
  World axes as rock_ring: ring in the XZ plane, finger along Y, top at +Z.

  control   0 ...................................... 100
  form      low, compact top  .......................  tall dunes, mass spreads
            (master: dune height 0.35 -> 1.5 mm, top width, how far the
             relief reaches down the sides, and scales the other effects)
  ridge     soft rolling dunes  .....................  knife crests, broad flats
            ridge mix 0.1 -> 0.8, valley power 1.0 -> 2.6, octaves 3 -> 5
  melt      crisp  ..................................  molten, folded, soft
            domain warp 0.3 -> 1.9, softening 0.06 -> 0.30 mm
  erosion   (shown as Scale) ripples ................  broad dunes (caves/honeycomb off)
            caves 0 -> 0.55, honeycomb 0 -> 0.9 density, cup depth
  lace      plain thin shank  .......................  strands and see-through
            gaps on the lower sides and bottom, reaching up the sides

  seeds (0 = studio look; ↻ on the website sends seed + 1)
  form_seed     the dune pattern
  ridge_seed    the crest pattern
  melt_seed     the flow (warp) field
  erosion_seed  where caves and honeycomb cells sit
  lace_seed     the strand pattern

LOST WAX (built in, after every other step)
  * protected core band (never carved): wall >= core_t, width >= core_w
  * metal thinner than min_feat is removed (it would not fill)
  * air gaps narrower than min_gap are closed (investment would break)
  * sealed internal voids are filled, floating pieces removed
  Features near those limits soften instead of failing.

Run outside Rhino / the site for testing:
  python desert_ring.py form=60 erosion=80 lace=40 --stl out.stl
"""

import math
import time

import numpy as np

VERSION = "desert_ring 0.1"
TWO_PI = 2.0 * math.pi
DENS_SILVER, DENS_14K, DENS_18K = 10.36, 13.07, 15.58   # g/cm3

CONTROLS = ("form", "ridge", "melt", "erosion", "lace", "angle")
SEEDS = ("form_seed", "ridge_seed", "melt_seed", "erosion_seed", "lace_seed", "angle_seed")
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


def sample(arr, fi, fj, fk):
    """trilinear sample at fractional indices, axis 0 wraps, others clamp"""
    n0, n1, n2 = arr.shape
    i0 = np.floor(fi).astype(np.int64)
    ti = fi - i0
    j = np.clip(fj, 0, n1 - 1.001)
    k = np.clip(fk, 0, n2 - 1.001)
    j0 = np.floor(j).astype(np.int64)
    k0 = np.floor(k).astype(np.int64)
    tj = j - j0
    tk = k - k0
    out = 0.0
    for a in (0, 1):
        wa = ti if a else 1 - ti
        ia = (i0 + a) % n0
        for b in (0, 1):
            wb = tj if b else 1 - tj
            for c in (0, 1):
                wc = tk if c else 1 - tk
                out = out + wa * wb * wc * arr[ia, j0 + b, k0 + c]
    return out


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
# STAGE 1  base band: profile around the ring
# ==========================================================================
def profile(P, G):
    """per-theta wall thickness T, width W, top weight tw, lower weight lw"""
    th = G.th.astype(np.float64)
    u = np.cos(th - math.radians(90.0))                 # 1 top, -1 bottom
    a = np.clip(u, 0, 1) ** P["top_focus"]               # top share
    b = np.clip(-u, 0, 1) ** 1.2                        # bottom share
    T = P["wall_side"] + (P["wall_top"] - P["wall_side"]) * a + (P["wall_bottom"] - P["wall_side"]) * b
    W = P["width_side"] + (P["width_top"] - P["width_side"]) * a + (P["width_bottom"] - P["width_side"]) * b
    tw = ((1.0 + u) * 0.5) ** P["top_focus"]            # 1 at the top, smooth
    # lower weight for the lace: 1 at the bottom, fading out partway up the sides
    reach = P["lace_reach"]                              # in u units: -1 bottom .. 1 top
    lw = smoothstep(reach, reach - 0.55, u)
    return T, W, tw, lw


def _dune_wave(phase, asym, r):
    """one dune per 2 pi: a long windward slope up to the crest, a shorter slip face down.
    r rounds the crest (melt) without lowering it: 0.02 knife .. 0.6 round."""
    f = np.mod(phase / TWO_PI, 1.0)
    x = np.where(f < asym, (asym - f) / asym, (f - asym) / (1.0 - asym))   # 0 crest .. 1 trough
    g = np.sqrt(x * x + r * r) - r
    h = 1.0 - g / (math.sqrt(1.0 + r * r) - r)
    return h * h * (3.0 - 2.0 * h) * 0.4 + h * 0.6    # soft troughs, crest stays at 1


def dunes(P, G, T, W, tw):
    """2D relief on the band, (nt, ny): radial height added to the dome.
    Dune waves with a crest angle (0 across the band .. 1 along the ring), a whole
    number of waves around the ring so the spacing is even all the way round.
    Wind bends the crests into sinuous, crossing lines and varies their height."""
    Rr = G.R_in + 1.5
    th = G.th[:, None].astype(np.float64)
    y = G.y[None, :].astype(np.float64)
    sz = max(P["dune_size"], 0.5)
    C = TWO_PI * Rr
    ang = P["dune_angle"] * math.radians(80.0)           # crest angle from the band axis
    N = int(round(C * math.cos(ang) / sz))               # waves around the ring (0 = along it)
    ky = TWO_PI * math.sin(ang) / sz                     # waves across the band
    wind = P["dune_wind"]
    cx = np.cos(th) * Rr / sz + 0 * y
    cz = np.sin(th) * Rr / sz + 0 * y
    cy = y / sz + 0 * th
    pw = Perlin(P["lace_seed"] * 31 + 5)
    pf = Perlin(P["form_seed"] * 31 + 1)
    pr = Perlin(P["ridge_seed"] * 31 + P["angle_seed"] * 7 + 2)
    bend = (0.2 + 1.6 * wind) * pw.fbm(cx * 0.6, cy * 0.6, cz * 0.6, 2)
    phase = N * th + ky * y + TWO_PI * bend
    asym, r = P["dune_asym"], P["dune_round"]
    h1 = _dune_wave(phase, asym, r)
    # a second, smaller set crossing the first (crossing dunes), more with wind
    N2 = int(round(C * math.cos(ang + 0.9) / (0.7 * sz)))
    ky2 = TWO_PI * math.sin(ang + 0.9) / (0.7 * sz)
    bend2 = (0.3 + 1.4 * wind) * pr.fbm(cx * 0.8 + 19.0, cy * 0.8, cz * 0.8, 2)
    h2 = _dune_wave(N2 * th + ky2 * y + TWO_PI * bend2, 1.0 - asym, r)
    mix = 0.1 + 0.3 * wind
    h = np.maximum(h1, h2 * 0.8) * mix + h1 * (1 - mix)
    # big dunes and small ones: slow height variation
    var = np.clip(0.5 + 1.4 * pf.fbm(cx * 0.3 + 40.0, cy * 0.3, cz * 0.3, 2), 0, 1)
    h = h * (1.0 - 0.6 * wind + 0.6 * wind * var)
    h = np.clip(h, 0, 1) ** P["dune_pow"]
    amp = P["dune_amp"] * (P["dune_side"] + (1 - P["dune_side"]) * tw)[:, None]
    return (amp * (h - P["dune_base"])).astype(np.float32)


def band_volume_g(B, G):
    """silver weight of the band before any carving (an upper bound)"""
    ins = B["rho"] > 0
    rr = (G.R_in + G.s)[None, None, :]
    vol = float((ins * rr).sum()) * G.dth * G.dy * G.ds / 1000.0
    return vol * DENS_SILVER


def stage_band_governed(P, G):
    """the weight governor: if the uncarved band would be heavier than the
    budget, lower the dunes and the top mass until it fits. Measured without
    the lace envelope (the lace only removes metal from it)."""
    P = dict(P)
    P["gov"] = 1.0
    Pm = dict(P, lace_width=0.0, lace_thick=0.0)
    g = band_volume_g(stage_band(Pm, G), G)
    base = dict((k, P[k]) for k in ("wall_top", "width_top"))
    for _ in range(4):
        if g <= P["budget_g"]:
            break
        f = max(0.3, P["gov"] * (P["budget_g"] / g) ** 1.6)
        P["gov"] = f
        P["wall_top"] = P["wall_side"] + (base["wall_top"] - P["wall_side"]) * (0.5 + 0.5 * f)
        P["width_top"] = P["width_side"] + (base["width_top"] - P["width_side"]) * (0.5 + 0.5 * f)
        Pm = dict(P, lace_width=0.0, lace_thick=0.0)
        g = band_volume_g(stage_band(Pm, G), G)
    B = stage_band(P, G)
    B["gov"] = P["gov"]
    B["band_g"] = g
    return B


def stage_band(P, G):
    """first field: dome section + dunes, the core, the lace region"""
    T, W, tw, lw = profile(P, G)
    rel = dunes(P, G, T, W, tw) * P["gov"]
    # edge wobble: the band edges wander a little (organic sides)
    pe = Perlin(P["form_seed"] * 31 + 7)
    Rr = G.R_in + 1.0
    ew = P["edge_wobble"] * (0.4 + 0.6 * tw)
    e_up = ew * pe.fbm(np.cos(G.th) * Rr / 2.5, 0.3, np.sin(G.th) * Rr / 2.5, 2)
    e_dn = ew * pe.fbm(np.cos(G.th) * Rr / 2.5 + 9.1, 4.7, np.sin(G.th) * Rr / 2.5, 2)
    Wl = W + P["lace_width"] * lw                       # lace envelope: wider ...
    T = T + P["lace_thick"] * lw                        # ... and a little thicker
    half_up = 0.5 * Wl + e_up
    half_dn = 0.5 * Wl + e_dn
    Y = G.y[None, :]
    half = np.where(Y >= 0, half_up[:, None], half_dn[:, None])
    t = np.clip(np.abs(Y) / half, 0, 1.2)
    p = P["dome_p"]
    dome = T[:, None] * np.clip(1.0 - t ** p, 0, 1) ** (1.0 / p)
    # relief only on the upper part of the dome (not on the bore edges)
    fade = smoothstep(0.0, 0.5, dome / np.maximum(T[:, None], 1e-6))
    Sout = dome + rel * fade                            # outer radial height (nt, ny)
    Sout = np.where(np.abs(Y) <= half, Sout, -(np.abs(Y) - half))
    S = G.S()
    rho = np.minimum(S, Sout[:, :, None] - S)
    # rounded inner edges (comfort): blend the bore with the band sides
    side = (half[:, :, None] - np.abs(Y)[:, :, None])
    rho = smin(rho, side + 0.35 * S, 0.35)
    # protected core: thin band hugging the bore, always metal
    core_t = P["core_t"]
    core_h = 0.5 * P["core_w"]
    core = np.minimum(np.minimum(S, core_t - S), core_h - np.abs(G.Y()))
    core = smin(core, 0.5 * (core_h - np.abs(G.Y())) + 0.5 * (core_t - S), 0.2)
    core = np.broadcast_to(core, G.shape).astype(np.float32)
    # inner liner: a smooth closed skin on the bore under the whole band,
    # except where the lace opens the lower band
    lt = P["liner_t"]
    liner = np.minimum(np.minimum(S, lt - S), side - 0.25)
    liner = liner - 10.0 * (P["lace_amt"] * lw)[:, None, None] * (P["lace_amt"] > 0)
    liner = np.broadcast_to(liner, G.shape).astype(np.float32)
    rho = np.maximum(rho, core)
    return dict(rho=rho.astype(np.float32), core=core, liner=liner,
                tw=tw.astype(np.float32), lw=lw.astype(np.float32), T=T, W=W)


# ==========================================================================
# STAGE 2  lace: the lower sides and bottom become strands with gaps
# ==========================================================================
def _unrolled(G, ii, jj, kk):
    """cylinder -> unrolled coordinates (arc at R_ref, y, s), in mm"""
    Rr = G.R_in + 1.0
    return ii * G.dth * Rr, G.y[jj], G.s[kk]


def _voronoi2(G, I, J, K, cell, stretch_a, seed, per_cell=1):
    """nearest two Voronoi sites in unrolled (a, y, s) space, periodic in a.
    Returns (border distance mm, f1 mm, id of the nearest cell, its attrs)."""
    Rr = G.R_in + 1.0
    period = TWO_PI * Rr
    ca = cell * stretch_a
    na = max(3, int(round(period / ca)))
    ca = period / na
    cs = np.array([ca, cell, cell])
    lo_y = int(math.floor(G.y[0] / cell)) - 2
    lo_s = int(math.floor(G.s[0] / cell)) - 2
    ny_ = int(math.ceil((G.y[-1] - G.y[0]) / cell)) + 5
    ns_ = int(math.ceil((G.s[-1] - G.s[0]) / cell)) + 5
    r = _rng(seed, 401)
    jit = 0.1 + 0.8 * r.rand(na, ny_, ns_, 3)
    attr = r.rand(na, ny_, ns_, 2)
    a, y, s = _unrolled(G, I.astype(np.float64), J, K)
    q = np.stack([a / cs[0], y / cs[1], s / cs[2]], 1)
    b0 = np.floor(q).astype(np.int64)
    d1 = np.full(len(I), 1e9)
    d2 = np.full(len(I), 1e9)
    p1 = np.zeros((len(I), 3))
    p2 = np.zeros((len(I), 3))
    c1 = np.zeros((len(I), 3), np.int64)
    for ox in (-1, 0, 1):
        for oy in (-1, 0, 1):
            for oz in (-1, 0, 1):
                c = b0 + (ox, oy, oz)
                ia = c[:, 0] % na
                iy = np.clip(c[:, 1] - lo_y, 0, ny_ - 1)
                iz = np.clip(c[:, 2] - lo_s, 0, ns_ - 1)
                pt = c + jit[ia, iy, iz]
                d = ((q - pt) * cs).astype(np.float64)
                d = (d * d).sum(1)
                closer = d < d1
                mid = (~closer) & (d < d2)
                d2 = np.where(closer, d1, np.where(mid, d, d2))
                p2 = np.where(closer[:, None], p1, np.where(mid[:, None], pt, p2))
                d1 = np.where(closer, d, d1)
                p1 = np.where(closer[:, None], pt, p1)
                c1 = np.where(closer[:, None], np.stack([ia, iy, iz], 1), c1)
    dv = (p2 - p1) * cs
    L = np.sqrt((dv * dv).sum(1)) + 1e-9
    border = (d2 - d1) / (2.0 * L)
    return border.astype(np.float32), np.sqrt(d1).astype(np.float32), attr[c1[:, 0], c1[:, 1], c1[:, 2]]


def stage_lace(P, G, B):
    """lower sides and bottom: the band (outside the protected core) turns into
    branching veins. The veins are the zero lines of a stretched noise field,
    so they are smooth, rounded and organic, with open gaps between them.
    They run mostly around the ring, like slow drips leaving the top mass."""
    rho = B["rho"].copy()
    amt = P["lace_amt"]
    if amt <= 0:
        return rho
    lw = B["lw"]
    a_ = (amt * lw).astype(np.float32)
    if a_.max() <= 0.01:
        return rho
    pv = Perlin(P["lace_seed"] * 31 + 3)
    c = max(P["lace_cell"], 0.3)
    Rr = G.R_in + 1.0
    X = (Rr * np.cos(G.th))[:, None] / (c * P["lace_stretch"]) + 0 * G.y[None, :]
    Z = (Rr * np.sin(G.th))[:, None] / (c * P["lace_stretch"]) + 0 * G.y[None, :]
    Y = G.y[None, :] / c + 0 * G.th[:, None]
    n1 = pv.fbm(X, Y, Z, 2, gain=0.45)
    n2 = pv.fbm(X * 1.9 + 7.3, Y * 1.9 - 3.1, Z * 1.9 + 1.7, 2, gain=0.45)
    # distance-like value (mm) to the nearest vein centre line
    d1 = np.abs(n1) / 0.30 * c * 0.5
    d2 = np.abs(n2) / 0.30 * c * 0.27
    d = np.minimum(d1, d2 + 0.22)                     # big veins + a few finer branches
    w = 0.5 * max(P["lace_wall"], P["min_feat"] * 1.2)
    veins2d = (w - d).astype(np.float32)              # > 0 on a vein
    # round the strands: shrink toward the outer face so they are not slabs
    S = G.S()
    T = B["T"][:, None, None]
    vein3 = veins2d[:, :, None] - 0.35 * np.clip(S - 0.6 * T, 0, None)
    laced = np.minimum(rho, np.maximum(vein3, B["core"]))
    a3 = a_[:, None, None]
    return (rho * (1 - a3) + laced * a3).astype(np.float32)


# ==========================================================================
# STAGE 3  erosion: caves (big scoops) and honeycomb (nested cups)
# ==========================================================================
def depth_field(rho, G, cap=2.5):
    """depth below the OUTER surface: the finger hole counts as metal here,
    so carving never starts from the inside of the ring"""
    ins = (rho > 0) | (G.S() <= 0.05)
    return (edt_capped(ins, G.sp, cap) - edt_capped(~ins, G.sp, 3 * G.res)).astype(np.float32)


def stage_erosion(P, G, rho, B):
    rho = rho.copy()
    tw = B["tw"]
    if P["cav_amt"] > 0:
        rho = _caves(P, G, rho, tw)
    if P["hc_amt"] > 0:
        rho = _honeycomb(P, G, rho, tw, B)
    return np.maximum(np.maximum(rho, B["core"]), B["liner"])


def _caves(P, G, rho, tw):
    depth = depth_field(rho, G)
    Rr = G.R_in + 1.0
    per = TWO_PI * Rr
    r = _rng(P["erosion_seed"], 11)
    S = P["cav_size"]
    na = max(3, int(round(per / S)))
    ca = per / na
    nyc = int(math.ceil((G.y[-1] - G.y[0]) / S)) + 1
    nsc = int(math.ceil((G.s[-1] - G.s[0]) / S)) + 1
    n = na * nyc * nsc
    jit = r.rand(n, 3)
    rad = P["cav_radius"] * S * (0.6 + 0.8 * r.rand(n))
    roll = r.rand(n)
    ia = np.repeat(np.arange(na), nyc * nsc)
    iy = np.tile(np.repeat(np.arange(nyc), nsc), na)
    iz = np.tile(np.arange(nsc), na * nyc)
    ca_ = (ia + jit[:, 0]) * ca
    cy = G.y[0] + (iy + jit[:, 1]) * S
    cs_ = G.s[0] + (iz + jit[:, 2]) * S
    fi = ca_ / (Rr * G.dth)
    fj = (cy - G.y[0]) / G.dy
    fk = (cs_ - G.s[0]) / G.ds
    d0 = sample(depth, fi, fj, fk)
    deep = 1.1
    ratio = d0 / (rad * deep)
    m = P["cav_mouth"]
    twc = np.interp(fi % G.nt, np.arange(G.nt), tw)
    prob = P["cav_amt"] * twc ** 1.5
    keep = np.nonzero((ratio > m - 0.35) & (ratio < m + 0.2) & (roll < prob))[0]
    if len(keep) == 0:
        return rho
    gd = np.gradient(depth, *G.sp)
    C = np.full(G.shape, 1e3, np.float32)
    rough = Perlin(P["erosion_seed"] * 31 + 13)
    for t in keep:
        g = np.array([sample(gg, fi[t:t + 1], fj[t:t + 1], fk[t:t + 1])[0] for gg in gd])
        nn = -g / (np.sqrt((g * g).sum()) + 1e-9)        # outward, in (a, y, s)
        e1 = np.array([1.0, 0.0, 0.0]) - nn * nn[0]       # along the ring
        L = math.sqrt(float(e1.dot(e1)))
        if L < 0.2:
            e1 = np.array([0.0, 1.0, 0.0]) - nn * nn[1]
            L = math.sqrt(float(e1.dot(e1)))
        e1 /= L
        e2 = np.cross(nn, e1)
        rr = rad[t]
        radii = np.array([rr * deep, rr * 1.25, rr])
        axes = np.stack([nn, e1, e2])
        ext = np.sqrt(((axes * radii[:, None]) ** 2).sum(0)) + 0.2
        i0 = int(math.floor(fi[t] - ext[0] / G.sp[0])) - 1
        i1 = int(math.ceil(fi[t] + ext[0] / G.sp[0])) + 2
        j0 = max(0, int(fj[t] - ext[1] / G.dy) - 1)
        j1 = min(G.ny, int(fj[t] + ext[1] / G.dy) + 2)
        k0 = max(0, int(fk[t] - ext[2] / G.ds) - 1)
        k1 = min(G.ns, int(fk[t] + ext[2] / G.ds) + 2)
        if j0 >= j1 or k0 >= k1:
            continue
        ii = np.arange(i0, i1)
        da = ((ii - fi[t]) * G.sp[0])[:, None, None]
        dy = (G.y[j0:j1] - cy[t])[None, :, None]
        ds = (G.s[k0:k1] - cs_[t])[None, None, :]
        u = (da * axes[0, 0] + dy * axes[0, 1] + ds * axes[0, 2]) / radii[0]
        v = (da * axes[1, 0] + dy * axes[1, 1] + ds * axes[1, 2]) / radii[1]
        w = (da * axes[2, 0] + dy * axes[2, 1] + ds * axes[2, 2]) / radii[2]
        d = (np.sqrt(u * u + v * v + w * w) - 1.0) * radii.min()
        if P["cav_rough"] > 0:
            f = 1.0 / max(0.5 * rr, 1e-3)
            d = d + P["cav_rough"] * rr * 1.5 * rough.fbm(da * f + t * 3.7, dy * f, ds * f, 2)
        im = ii % G.nt
        sub = C[im][:, j0:j1, k0:k1]
        C[np.ix_(im, np.arange(j0, j1), np.arange(k0, k1))] = smin(sub, d.astype(np.float32), 0.15 * S)
    return smin(rho, C, 0.25 * P["cav_radius"] * S)


def _honeycomb(P, G, rho, tw, B):
    for lev in range(int(P["hc_levels"])):
        S = P["hc_size"] * (P["hc_shrink"] ** lev)
        wall = max(P["hc_wall"], P["min_feat"] * 1.15)
        if S < 2.2 * wall:
            break
        depth = gaussian(depth_field(rho, G), (0.8, 0.8, 0.8))
        D = P["hc_depth"] * S
        band = (depth > -1.5 * G.res) & (depth < 1.6 * D) & (tw[:, None, None] > 0.03)
        I, J, K = np.nonzero(band)
        if len(I) == 0:
            continue
        border, f1, attr = _voronoi2(G, I, J, K, S, 1.0, P["erosion_seed"] * 7 + lev)
        act = attr[:, 0] < P["hc_amt"] * tw[I] ** 0.8
        dvar = 0.6 + 0.8 * attr[:, 1]
        t = f1 / (f1 + border + 1e-9)
        Dc = D * dvar * (1.0 - 0.6 * t * t)
        dep = depth[I, J, K]
        u = np.clip(dep / np.maximum(Dc, 1e-6), 0, 1)
        wl = wall * (1.0 + 0.8 * (1.0 - u) ** 2)           # slight lip at the mouth
        kr = 0.25 * wall + 0.1 * D
        d_wall = wl * 0.5 - border
        dcav = smax(d_wall, dep - Dc, kr)
        out = np.where(act, dcav, 1e3).astype(np.float32)
        rho[I, J, K] = smin(rho[I, J, K], out, 0.2 * wall)
    return rho


# ==========================================================================
# STAGE 4  melt + lost-wax rules
# ==========================================================================
def stage_melt(P, G, rho, B):
    """the molten softening, before erosion so the carving stays readable"""
    m = max(P["melt"], 0.5 * G.res)
    rho = gaussian(rho, (m / G.sp[0], m / G.sp[1], m / G.sp[2]))
    return np.maximum(np.maximum(rho, B["core"]), B["liner"])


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
STAGE_KEYS = {
    "band": ["ring_size", "res", "wall_bottom", "wall_side", "wall_top", "width_bottom", "width_side",
             "width_top", "top_focus", "dome_p", "core_t", "core_w", "liner_t", "lace_amt", "edge_wobble", "dune_amp",
             "dune_size", "dune_gain", "dune_pow", "dune_base", "dune_side",
             "dune_warp", "dune_wind", "dune_asym", "dune_round", "dune_angle", "lace_reach", "lace_width", "lace_thick",
             "budget_g", "form_seed", "ridge_seed", "melt_seed", "lace_seed", "angle_seed"],
    "lace": ["lace_amt", "lace_cell", "lace_stretch", "lace_wall", "lace_seed", "min_feat", "melt"],
    "erosion": ["cav_amt", "cav_size", "cav_radius", "cav_mouth", "cav_rough", "hc_amt", "hc_size",
                "hc_levels", "hc_shrink", "hc_wall", "hc_depth", "erosion_seed"],
    "finish": ["min_feat", "min_gap"],
    "mesh": [],
}


def generate(P, cache=None):
    if cache is None:
        cache = {}
    R_in = 0.5 * (11.63 + 0.8128 * P["ring_size"])
    s_max = max(P["wall_top"] + P["dune_amp"] * (1 - P["dune_base"]),
                P["wall_bottom"] + P["lace_thick"]) + 0.6
    y_half = 0.5 * max(P["width_top"], P["width_side"] + P["lace_width"],
                       P["width_bottom"] + P["lace_width"]) + P["edge_wobble"] + 0.6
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

    B = stage("band", lambda: stage_band_governed(P, G))
    rho = stage("lace", lambda: stage_melt(P, G, stage_lace(P, G, B), B))
    rho = stage("erosion", lambda: stage_erosion(P, G, rho, B))
    rho, fixes = stage("finish", lambda: stage_finish(P, G, rho, B))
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
                gov=B["gov"],
                grid=(G.nt, G.ny, G.ns))


# ==========================================================================
# WEBSITE LAYER  -  five 0-100 controls -> engine parameters
# ==========================================================================
FIXED = {
    "top_focus": 1.4, "dome_p": 2.3,
    "core_t": 1.25, "core_w": 2.4,          # protected core (mm), never scaled down
    "dune_base": 0.35, "dune_gain": 0.5, "dune_side": 0.25,
    "cav_radius": 0.55, "cav_mouth": 0.5, "cav_rough": 0.3,
    "hc_levels": 2, "hc_shrink": 0.55,
    "lace_stretch": 1.7,
    "min_feat": 0.55, "min_gap": 0.45,       # lost wax limits (mm), never scaled
    "liner_t": 0.7,                          # closed inner skin under the band (mm)
}


def _num(v, default, lo, hi):
    try:
        f = float(v)
        if f != f:
            f = default
    except (TypeError, ValueError):
        f = default
    return clamp(f, lo, hi)


def map_controls(form=50, ridge=50, melt=50, erosion=50, lace=50, ring_size=8.5, quality=0,
                 form_seed=0, ridge_seed=0, melt_seed=0, erosion_seed=0, lace_seed=0,
                 angle=50, angle_seed=0):
    c = {
        "form": _num(form, 50, 0, 100), "ridge": _num(ridge, 50, 0, 100),
        "melt": _num(melt, 50, 0, 100), "erosion": _num(erosion, 50, 0, 100),
        "lace": _num(lace, 50, 0, 100), "angle": _num(angle, 50, 0, 100),
        "ring_size": round(_num(ring_size, 8.5, 3, 16), 2),
        "quality": int(round(_num(quality, 0, 0, 2))),
    }
    for name, v in zip(SEEDS, (form_seed, ridge_seed, melt_seed, erosion_seed, lace_seed, angle_seed)):
        c[name] = int(round(_num(v, 0, 0, SEED_MAX)))
    t = dict((k, c[k] / 100.0) for k in CONTROLS)
    P = dict(FIXED)
    P["ring_size"] = c["ring_size"]
    P["res"] = QUALITY_RES[c["quality"]]
    P["form_seed"] = 11 + c["form_seed"]
    P["ridge_seed"] = 23 + c["ridge_seed"]
    P["melt_seed"] = 37 + c["melt_seed"]
    P["erosion_seed"] = 53 + c["erosion_seed"]
    P["lace_seed"] = 71 + c["lace_seed"]
    P["angle_seed"] = 89 + c["angle_seed"]
    # ring size: walls and widths follow 60 % of the diameter change,
    # features follow it fully, lost-wax limits and the core never shrink
    k = (11.63 + 0.8128 * c["ring_size"]) / REF_ID
    kt = 1.0 + 0.6 * (k - 1.0)
    I = 0.55 + 0.9 * t["form"]                    # master intensity 0.55 .. 1.45
    P["budget_g"] = 7.0 * k * kt * kt             # silver 925, before carving and lace (8 g cap at US 8.5)
    # ---- 1 form (master): mass of the top, dune height, spread down the sides
    P["wall_bottom"] = 1.45 * kt
    P["wall_side"] = (1.55 + 0.25 * t["form"]) * kt
    P["wall_top"] = (2.5 + 1.2 * t["form"]) * kt
    P["width_bottom"] = 2.5 * kt
    P["width_side"] = (3.0 + 0.8 * t["form"]) * kt
    P["width_top"] = (5.6 + 2.8 * t["form"]) * kt
    P["dune_amp"] = (0.9 + 1.9 * t["form"]) * k
    P["dune_side"] = 0.12 + 0.3 * t["form"]
    P["top_focus"] = 1.6 - 0.7 * t["form"]
    P["edge_wobble"] = (0.15 + 0.35 * t["form"]) * k
    # ---- 2 ridge: gentle swells -> steep slip faces over flat troughs
    P["dune_asym"] = 0.5 + 0.35 * t["ridge"]      # windward share of each dune
    P["dune_pow"] = 0.9 + 0.8 * t["ridge"]
    # ---- 3 melt: rounds the crests only, heights and spacing stay
    P["dune_round"] = 0.02 + 0.6 * t["melt"] ** 1.5
    P["dune_warp"] = 0.0
    P["melt"] = 0.1 * k                           # light fixed skin softening
    # ---- 4 scale (the old "erosion" slot, key kept so codes and the site stay valid):
    # dune wavelength, small ripples -> a few broad dunes. Caves and honeycomb are off.
    P["dune_size"] = (2.0 * 7.0 ** t["erosion"]) * k   # 2 .. 14 mm, 5.3 at 50
    P["dune_amp"] = P["dune_amp"] * (0.65 + 0.6 * t["erosion"])   # bigger dunes stand taller
    # ---- 6 angle: crests across the band (0) -> diagonal (50) -> along the ring (100)
    P["dune_angle"] = t["angle"]
    P["cav_amt"] = 0.0
    P["cav_size"] = (3.0 + 0.8 * t["form"]) * k
    P["hc_amt"] = 0.0
    P["hc_size"] = 2.6 * k
    P["hc_wall"] = 0.6
    P["hc_depth"] = 0.55
    # ---- 5 wind (the old "lace" slot, key kept): straight parallel crests ->
    # sinuous, crossing dunes of mixed height. Lace is off.
    P["dune_wind"] = t["lace"]
    P["lace_amt"] = 0.0
    P["lace_reach"] = -0.75
    P["lace_width"] = 0.0
    P["lace_thick"] = 0.0
    P["lace_cell"] = 2.6 * k
    P["lace_wall"] = 0.7
    return P, c


def build_ring(form=50, ridge=50, melt=50, erosion=50, lace=50, ring_size=8.5, quality=0,
               form_seed=0, ridge_seed=0, melt_seed=0, erosion_seed=0, lace_seed=0,
               angle=50, angle_seed=0, cache=None):
    """returns (engine output dict or None, info dict)"""
    t0 = time.time()
    P, used = map_controls(form, ridge, melt, erosion, lace, ring_size, quality,
                           form_seed, ridge_seed, melt_seed, erosion_seed, lace_seed, angle, angle_seed)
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
