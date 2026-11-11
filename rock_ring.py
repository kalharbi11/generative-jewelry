# -*- coding: utf-8 -*-
"""
WEBSITE RING  -  customer-facing rock ring generator
=====================================================
Headless Grasshopper Python 3 component for Rhino Compute (Rhino 8).
Five customer controls, each 0-100, mapped into a safe, tested range of the
full rock-ring engine. Everything else is fixed to the studio look.

  50 on every control = the reference look: a slim band of even thickness,
  rocky all round, chisel facets on the outer and upper side faces.
  0 and 100 only push a little calmer / bolder from there.

  control   0 ...................................... 100
  form      calmer rock  ............................  bolder rock
            form_intensity 0.65 -> 1.35 (eases ~15% when flow and mass are
            both high, so the all-max ring stays wearable)
  cuts      few chisel cuts  ........................  many chisel cuts
            cut_count 5 -> 20, cut_merge 1.0 -> 2.5 (linked to the count)
  flow      sits straight  ..........................  wanders and leans
            sway 0.15 -> 0.9 mm, roll 4 -> 14 deg, edge_wobble 0.15 -> 0.35 mm
  mass      slimmer  ....  heavier (50)  ....  squared-off top (70, holds above)
            0-50:  top wall 2.9 -> 3.7 mm, top width 4.2 -> 5.2 mm, lumps and swell up
            50-70: top_square 0 -> 1 (shoulders fill toward a flatter, boxier top);
                   sides, lumps and swell thin slightly
            wall 2.6/2.8 -> 2.9/3.6 mm (bottom/top), width 3.9/4.4 -> 4.5/5.4 mm,
            lump_amp 0.6 -> 1.0 mm, swell 0.15 -> 0.30
  shards    few soft chips  .........................  many crisp chips
            shard_depth 0.15 -> 0.6 mm, coverage 0.35 -> 0.7,
            cell size 3.0 -> 2.0 mm, blend 0.18 -> 0.08

  seeds (one per control, integers 0-99999, default 0 = studio look)
  form_seed    re-rolls the organic masses   } combined: lumps belong to
  mass_seed    re-rolls the organic masses   } both form and mass
  cuts_seed    re-rolls cut placement and shapes
  flow_seed    re-rolls the sway / lean / swelling pattern
  shards_seed  re-rolls the chip pattern
  A "regenerate" button on the website just sends seed + 1. Every seed
  only changes its own layer, so the customer keeps everything else.

  extra inputs (optional)
  ring_size  US size, 3-16 (default 8.5)
  quality    0 preview  (0.32 mm mesh, ~0.6 s in CPython)
             1 standard (0.20 mm, ~1.2 s)
             2 export   (0.12 mm, ~2.9 s, for production STL)

The wall never goes below 2.0 mm (2.3 mm at the bottom of the shank) for any
combination of inputs, and the bore is exact for the ring size.

GRASSHOPPER / RHINO COMPUTE SETUP
---------------------------------
1. Python 3 Script component. Paste this file.
2. Inputs (right-click > rename; Item Access; type hint float, or int for
   the seeds and quality):
     form, cuts, flow, mass, shards,
     form_seed, cuts_seed, flow_seed, mass_seed, shards_seed,
     ring_size, quality
   Missing inputs fall back to their defaults, so you can add them gradually.
3. Outputs:  ring   -> the closed mesh (finger axis = world Y, mm)
             info   -> JSON string for the website (see below)
4. For Compute, feed the inputs from contextual "Get Number" / "Get Integer"
   components (Params > Util) with the SAME names, and send the outputs to
   "Context Bake" (ring) and "Context Print" (info). Those names are the API.

info JSON:
  ok, error, version, ms, ring_size, inner_diameter_mm, circumference_mm,
  min_wall_mm, min_wall_floor_mm, band_width_mm [min, max], max_wall_mm,
  volume_cm3, weight_g {silver925, gold14k, gold18k}, vertices, faces,
  controls {the 5 inputs as used}, resolved {every engine parameter}

Results are cached (last 8 requests per Compute worker), so a customer moving
one control back and forth is instant. Same inputs -> identical ring on any
machine (built-in deterministic random generator).

Run it outside Rhino for testing:
  python website_ring.py form=60 cuts=40 flow=50 mass=50 shards=30 --stl out.stl
"""

import math
import bisect

try:
    _xr = xrange           # noqa: F821  (IronPython / Py2)
except NameError:
    _xr = range

# --------------------------------------------------------------------------
# PARAMETERS   (group, name, default, min, max, decimals, description)
#              decimals: 0 = integer slider, -1 = boolean toggle
# --------------------------------------------------------------------------
PARAMS = [
    # ------------------------------------------------------------------ RING
    ("RING", "ring_size", 8.5, 3, 16, 2, "US ring size. Inner diameter = 11.63 + 0.8128 x size (mm)"),
    ("RING", "inner_diameter", 0.0, 0, 30, 2, "Override inner diameter in mm (0 = use ring_size)"),
    ("RING", "width_bottom", 4.2, 2.5, 16, 2, "Band width at the bottom (mm)"),
    ("RING", "width_top", 6.0, 2.5, 20, 2, "Band width at the top (mm)"),
    ("RING", "wall_bottom", 2.7, 2.0, 5, 2, "Wall thickness at the bottom before form (mm)"),
    ("RING", "wall_top", 3.6, 2.0, 9, 2, "Wall thickness at the top before form (mm)"),
    ("RING", "wall_side", 0.0, 0, 6, 2, "Wall at the sides (3 and 9 o'clock); 0 = auto between bottom and top"),
    ("RING", "width_side", 0.0, 0, 12, 2, "Band width at the sides; 0 = auto between bottom and top"),
    ("RING", "top_focus", 1.5, 0.3, 6, 2, "How concentrated the heavy top is (low = even band)"),
    ("RING", "top_square", 0.0, 0, 1, 2, "Squares off the top: shoulders fill toward a flatter, boxier top (0 = round)"),
    ("RING", "mass_angle", 0, -90, 90, 0, "Rotate the heavy part off-centre (degrees)"),
    ("RING", "profile_round", 0.6, 0, 1, 2, "Cross-section: 0 boxy -> 1 round D-shape"),
    ("RING", "comfort_fit", 0.5, 0, 1, 2, "Inner comfort dome (0 = flat bore)"),
    ("RING", "edge_ramp", 1.2, 0, 3, 2, "Rock form fades in over this height above the inner edge (mm)"),
    # ------------------------------------------------------------ SAFETY
    ("SAFETY FLOOR", "min_wall", 2.0, 1.6, 3.5, 2, "Minimum radial wall anywhere (mm)"),
    ("SAFETY FLOOR", "min_wall_bottom", 2.3, 1.6, 3.5, 2, "Minimum radial wall at the bottom (mm)"),
    ("SAFETY FLOOR", "min_width", 2.5, 1.6, 8, 2, "Minimum protected shank width (mm)"),
    ("SAFETY FLOOR", "cut_limit", 1.5, 0.3, 4, 2, "Deepest any cut may go below the base band (mm)"),
    # ------------------------------------------------------------ MASTER
    ("FORM MASTER", "form_intensity", 1.0, 0, 2.5, 2, "0 plain band  ->  2.5 exaggerated rock"),
    ("FORM MASTER", "master_seed", 0, 0, 999, 0, "Re-rolls every random layer at once"),
    ("FORM MASTER", "bottom_calm", 0.6, 0, 1, 2, "Keeps the bottom of the shank quiet (comfort)"),
    ("FORM MASTER", "side_relief", 1.0, 0, 1, 2, "Rock relief at the sides relative to the top (1 = same)"),
    # -------------------------------------------------------------- FLOW
    ("FLOW", "flow_waves", 3, 1, 8, 0, "Undulations around the ring (swell, roll, sway)"),
    ("FLOW", "swell", 0.35, 0, 0.8, 2, "Thickness swells / pinches along the ring (fraction)"),
    ("FLOW", "swell_width", 0.25, 0, 0.6, 2, "Width swells / pinches along the ring (fraction)"),
    ("FLOW", "roll", 15, 0, 45, 0, "Section rolls / leans side to side (degrees)"),
    ("FLOW", "sway", 0.5, 0, 3, 2, "Band wanders along the finger (mm)"),
    ("FLOW", "edge_wobble", 0.3, 0, 2, 2, "Irregular band edges (mm)"),
    ("FLOW", "flow_seed", 1, 0, 999, 0, "Seed"),
    # ------------------------------------------------------------- LUMPS
    ("LUMPS", "lump_amp", 1.0, 0, 3, 2, "Height of the organic masses (mm)"),
    ("LUMPS", "lump_scale", 7.0, 1.5, 20, 2, "Size of the masses (mm)"),
    ("LUMPS", "lump_octaves", 2, 1, 5, 0, "Detail levels"),
    ("LUMPS", "lump_ridge", 0.3, 0, 1, 2, "0 smooth pebbles -> 1 sharp rocky ridges"),
    ("LUMPS", "lump_warp", 0.6, 0, 2, 2, "Domain warp: flowing / molten distortion"),
    ("LUMPS", "lump_center", 0.0, 0, 1, 2, "0 lumps only add material, 0.5 they add and carve equally"),
    ("LUMPS", "lump_seed", 3, 0, 999, 0, "Seed"),
    # ----------------------------------------------------------- STRANDS
    ("STRANDS", "strand_amp", 0.8, 0, 2.5, 2, "Height of the helical folds (mm)"),
    ("STRANDS", "strand_turns", 3, -8, 8, 0, "How many times the folds spiral around the band"),
    ("STRANDS", "strand_count", 2, 1, 6, 0, "Number of folds"),
    ("STRANDS", "strand_sharp", 2.5, 0.3, 8, 2, "Fold width: low = soft rolls, high = thin ridges"),
    ("STRANDS", "strand_skew", 0.6, 0, 1, 2, "0 symmetric roll -> 1 crisp one-sided crease"),
    ("STRANDS", "strand_wander", 0.6, 0, 2, 2, "Organic wander of the fold paths"),
    # ------------------------------------------------------------ SHARDS
    ("SHARDS", "shard_depth", 0.35, 0, 2, 2, "Depth of the Voronoi chip facets (mm)"),
    ("SHARDS", "shard_size", 2.8, 0.8, 10, 2, "Facet cell size (mm)"),
    ("SHARDS", "shard_coverage", 0.45, 0, 1, 2, "Fraction of cells that are chipped"),
    ("SHARDS", "shard_blend", 0.15, 0, 1, 2, "0 crisp steps between facets -> 1 soft"),
    ("SHARDS", "shard_seed", 9, 0, 999, 0, "Seed"),
    # ----------------------------------------------------------- TERRACE
    ("TERRACE", "terrace_step", 0.0, 0, 1.5, 2, "Height of stepped plateaus (0 = off) (mm)"),
    ("TERRACE", "terrace_soft", 0.3, 0.02, 1, 2, "Softness of the risers"),
    # -------------------------------------------------------------- CUTS
    ("CUTS", "cut_count", 7, 0, 30, 0, "Number of chisel cuts"),
    ("CUTS", "cut_length", 7.0, 1.5, 15, 2, "Length of a cut along the chisel stroke (mm)"),
    ("CUTS", "cut_width", 5.0, 1, 15, 2, "Width across the stroke (large = cuts the whole band)"),
    ("CUTS", "cut_depth", 0.8, 0, 2.5, 2, "Depth at the middle of the cut (mm)"),
    ("CUTS", "cut_angle", 35, 0, 90, 0, "Stroke direction: 0 along the ring, 90 across the band"),
    ("CUTS", "cut_angle_var", 50, 0, 90, 0, "Random spread of the stroke direction (degrees)"),
    ("CUTS", "cut_wedge", 0.5, 0, 1, 2, "0 even depth, 1 wedge: starts at zero and deepens"),
    ("CUTS", "cut_taper", 0.4, 0, 1, 2, "0 rectangular, 1 triangular: narrow start, wide end"),
    ("CUTS", "cut_tilt", 15, 0, 45, 0, "Random sideways roll of the facet (degrees)"),
    ("CUTS", "cut_stop", 0.6, 0, 1, 2, "End walls: 0 soft ramps, 1 steep chisel stops"),
    ("CUTS", "cut_merge", 1.0, 0, 4, 2, "Bridge cuts closer than this (mm) to remove thin fins"),
    ("CUTS", "cut_top_bias", 0.5, 0, 1, 2, "Concentrate cuts on the top"),
    ("CUTS", "cut_seed", 7, 0, 999, 0, "Seed"),
    # ------------------------------------------------------------ OUTPUT
    ("OUTPUT", "resolution", 0.25, 0.08, 0.6, 3, "Mesh spacing (mm). 0.25 explore, 0.1 export"),
]

DEFAULTS = dict((p[1], p[2]) for p in PARAMS)
SPEC = dict((p[1], p) for p in PARAMS)

INNER_RELIEF = 0.15    # reserved for step-2 texture inside the bore (mm)
FLOOR_SOFT = 0.10      # softness of the thickness clamp (mm)
CUT_ARC_BLEND = 1.0    # cut vertex placement: 0 projection, 1 arc-length
CUT_SNAP = True        # snap a vertex onto each cut corner
CUT_CORNERS = False    # experimental: pin corners to vertices (off: it bunches vertices)
TWO_PI = 2.0 * math.pi
DENS_SILVER, DENS_14K, DENS_18K = 10.36, 13.07, 15.58   # g/cm3


# --------------------------------------------------------------------------
# math helpers
# --------------------------------------------------------------------------
def clamp(x, a, b):
    return a if x < a else (b if x > b else x)


def smoothstep(e0, e1, x):
    if e0 == e1:
        return 0.0 if x < e0 else 1.0
    t = (x - e0) / (e1 - e0)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def smin(a, b, k):
    """polynomial smooth minimum"""
    if k <= 0.0:
        return a if a < b else b
    h = k - abs(a - b)
    if h <= 0.0:
        return a if a < b else b
    h /= k
    return (a if a < b else b) - h * h * k * 0.25


def smax(a, b, k):
    return -smin(-a, -b, k)


def soft_union(a, b, k):
    """smooth max whose blend radius fades out as b -> 0 (no seams at footprints)"""
    if b <= 0.0:
        return a
    kk = k * (b / k if b < k else 1.0)
    return smax(a, b, kk)


def soft_relu(x, k):
    """smooth max(x, 0)"""
    if k <= 0.0:
        return x if x > 0.0 else 0.0
    if x >= k:
        return x
    if x <= -k:
        return 0.0
    h = (k - abs(x)) / k
    return (x if x > 0.0 else 0.0) + h * h * k * 0.25


def v_norm(v):
    L = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1e-12
    return (v[0] / L, v[1] / L, v[2] / L)


def v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_rot(v, axis, ang):
    """rotate v around unit axis (Rodrigues)"""
    c, s = math.cos(ang), math.sin(ang)
    d = v_dot(axis, v)
    cr = v_cross(axis, v)
    return (v[0] * c + cr[0] * s + axis[0] * d * (1 - c),
            v[1] * c + cr[1] * s + axis[1] * d * (1 - c),
            v[2] * c + cr[2] * s + axis[2] * d * (1 - c))


# --------------------------------------------------------------------------
# deterministic randomness (identical in IronPython 2.7 and CPython 3)
# --------------------------------------------------------------------------
_M32 = 0xFFFFFFFF


def _mix(h):
    h &= _M32
    h ^= h >> 16
    h = (h * 0x7feb352d) & _M32
    h ^= h >> 15
    h = (h * 0x846ca68b) & _M32
    h ^= h >> 16
    return h


class Rng(object):
    def __init__(self, seed):
        self.s = _mix(int(seed) * 2654435761 + 0x9E3779B9) or 0x2545F491
        for _ in range(4):
            self.next()

    def next(self):
        x = self.s
        x ^= (x << 13) & _M32
        x ^= x >> 17
        x ^= (x << 5) & _M32
        self.s = x & _M32
        return self.s

    def random(self):
        return (self.next() >> 8) / 16777216.0

    def uniform(self, a, b):
        return a + (b - a) * self.random()

    def gauss(self):
        u1 = max(self.random(), 1e-9)
        return math.sqrt(-2.0 * math.log(u1)) * math.cos(TWO_PI * self.random())

    def unit(self):
        z = self.uniform(-1.0, 1.0)
        a = self.uniform(0.0, TWO_PI)
        r = math.sqrt(1.0 - z * z)
        return (r * math.cos(a), r * math.sin(a), z)


def hash3(ix, iy, iz, seed):
    return _mix((ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791) ^ (seed * 2654435761))


# --------------------------------------------------------------------------
# noise
# --------------------------------------------------------------------------
_G = [(1, 1, 0), (-1, 1, 0), (1, -1, 0), (-1, -1, 0), (1, 0, 1), (-1, 0, 1),
      (1, 0, -1), (-1, 0, -1), (0, 1, 1), (0, -1, 1), (0, 1, -1), (0, -1, -1),
      (1, 1, 0), (0, -1, 1), (-1, 1, 0), (0, -1, -1)]
_GX = [g[0] for g in _G]
_GY = [g[1] for g in _G]
_GZ = [g[2] for g in _G]


class Perlin(object):
    def __init__(self, seed):
        r = Rng(seed * 7919 + 17)
        p = list(range(256))
        for i in range(255, 0, -1):
            j = min(i, int(r.random() * (i + 1)))
            p[i], p[j] = p[j], p[i]
        self.p = p + p
        self.ox = r.random() * 97.0
        self.oy = r.random() * 97.0
        self.oz = r.random() * 97.0

    def noise(self, x, y, z):
        x += self.ox
        y += self.oy
        z += self.oz
        fx = math.floor(x)
        fy = math.floor(y)
        fz = math.floor(z)
        X = int(fx) & 255
        Y = int(fy) & 255
        Z = int(fz) & 255
        x -= fx
        y -= fy
        z -= fz
        u = x * x * x * (x * (x * 6.0 - 15.0) + 10.0)
        v = y * y * y * (y * (y * 6.0 - 15.0) + 10.0)
        w = z * z * z * (z * (z * 6.0 - 15.0) + 10.0)
        p = self.p
        A = p[X] + Y
        AA = p[A] + Z
        AB = p[A + 1] + Z
        B = p[X + 1] + Y
        BA = p[B] + Z
        BB = p[B + 1] + Z
        gx, gy, gz = _GX, _GY, _GZ
        x1 = x - 1.0
        y1 = y - 1.0
        z1 = z - 1.0
        h = p[AA] & 15
        n000 = gx[h] * x + gy[h] * y + gz[h] * z
        h = p[BA] & 15
        n100 = gx[h] * x1 + gy[h] * y + gz[h] * z
        h = p[AB] & 15
        n010 = gx[h] * x + gy[h] * y1 + gz[h] * z
        h = p[BB] & 15
        n110 = gx[h] * x1 + gy[h] * y1 + gz[h] * z
        h = p[AA + 1] & 15
        n001 = gx[h] * x + gy[h] * y + gz[h] * z1
        h = p[BA + 1] & 15
        n101 = gx[h] * x1 + gy[h] * y + gz[h] * z1
        h = p[AB + 1] & 15
        n011 = gx[h] * x + gy[h] * y1 + gz[h] * z1
        h = p[BB + 1] & 15
        n111 = gx[h] * x1 + gy[h] * y1 + gz[h] * z1
        a0 = n000 + u * (n100 - n000)
        a1 = n010 + u * (n110 - n010)
        a2 = n001 + u * (n101 - n001)
        a3 = n011 + u * (n111 - n011)
        b0 = a0 + v * (a1 - a0)
        b1 = a2 + v * (a3 - a2)
        return b0 + w * (b1 - b0)

    def fbm(self, x, y, z, octaves):
        s = 0.0
        a = 1.0
        norm = 0.0
        f = 1.0
        for o in range(octaves):
            s += a * self.noise(x * f + o * 17.31, y * f - o * 9.73, z * f + o * 5.17)
            norm += a
            a *= 0.5
            f *= 2.03
        return s / norm

    def loop(self, th, waves, zoff, octaves=1):
        """smooth periodic noise around the ring, roughly in [-1, 1]"""
        rho = 0.32 * waves
        return clamp(self.fbm(math.cos(th) * rho, math.sin(th) * rho, zoff, octaves) / 0.45,
                     -1.0, 1.0)


class Worley(object):
    """3D cellular noise: the two nearest feature points and the distance to their border"""

    def __init__(self, seed):
        self.seed = int(seed)
        self.cache = {}

    def cell(self, ix, iy, iz):
        key = (ix, iy, iz)
        c = self.cache.get(key)
        if c is None:
            h = hash3(ix, iy, iz, self.seed)
            r = []
            for _ in range(7):
                h = _mix(h + 0x9E3779B9)
                r.append(h / 4294967296.0)
            c = (ix + 0.1 + 0.8 * r[0], iy + 0.1 + 0.8 * r[1], iz + 0.1 + 0.8 * r[2],
                 r[3], r[4], r[5], r[6])
            self.cache[key] = c
        return c

    def query(self, x, y, z):
        ix = int(math.floor(x))
        iy = int(math.floor(y))
        iz = int(math.floor(z))
        key = (ix, iy, iz)
        nb = self.nbr.get(key) if hasattr(self, "nbr") else None
        if nb is None:
            if not hasattr(self, "nbr"):
                self.nbr = {}
            cell = self.cell
            nb = [cell(ix + dx, iy + dy, iz + dz)
                  for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)]
            self.nbr[key] = nb
        d1 = d2 = 1e9
        c1 = c2 = None
        for c in nb:
            ex = c[0] - x
            ey = c[1] - y
            ez = c[2] - z
            d = ex * ex + ey * ey + ez * ez
            if d < d1:
                d2, c2 = d1, c1
                d1, c1 = d, c
            elif d < d2:
                d2, c2 = d, c
        bx = c2[0] - c1[0]
        by = c2[1] - c1[1]
        bz = c2[2] - c1[2]
        L = math.sqrt(bx * bx + by * by + bz * bz) or 1e-9
        return c1, c2, (d2 - d1) / (2.0 * L)


# --------------------------------------------------------------------------
# smooth fields: evaluate on a coarse lattice, Catmull-Rom up to the grid
# --------------------------------------------------------------------------
_STRIDES = (1, 2, 3, 4, 6)


def _pick_stride(target, cell):
    s = 1
    for c in _STRIDES:
        if c * cell <= target:
            s = c
    return s


def _cr(t):
    t2 = t * t
    t3 = t2 * t
    return (-0.5 * t3 + t2 - 0.5 * t, 1.5 * t3 - 2.5 * t2 + 1.0,
            -1.5 * t3 + 2.0 * t2 + 0.5 * t, 0.5 * t3 - 0.5 * t2)


def coarse_fields(nt, M, si, sj, fn, nf):
    ci = nt // si
    cj = M // sj
    coarse = [[[0.0] * cj for _ in range(ci)] for _ in range(nf)]
    for a in _xr(ci):
        for b in _xr(cj):
            vals = fn(a * si, b * sj)
            for f in range(nf):
                coarse[f][a][b] = vals[f]
    wj = [_cr(r / sj) for r in range(sj)]
    wi = [_cr(r / si) for r in range(si)]
    out = []
    for f in range(nf):
        G = coarse[f]
        rows = []
        for a in _xr(ci):
            row = G[a]
            if sj == 1:
                rows.append(list(row))
                continue
            full = [0.0] * M
            for j in _xr(M):
                b = j // sj
                w = wj[j - b * sj]
                full[j] = (w[0] * row[(b - 1) % cj] + w[1] * row[b] +
                           w[2] * row[(b + 1) % cj] + w[3] * row[(b + 2) % cj])
            rows.append(full)
        res = [0.0] * (nt * M)
        for i in _xr(nt):
            a = i // si
            base = i * M
            if si == 1:
                r1 = rows[a]
                for j in _xr(M):
                    res[base + j] = r1[j]
                continue
            w0, w1, w2, w3 = wi[i - a * si]
            r0 = rows[(a - 1) % ci]
            r1 = rows[a]
            r2 = rows[(a + 1) % ci]
            r3 = rows[(a + 2) % ci]
            for j in _xr(M):
                res[base + j] = w0 * r0[j] + w1 * r1[j] + w2 * r2[j] + w3 * r3[j]
        out.append(res)
    return out


def _round12(x, lo):
    return max(lo, int(round(x / 12.0)) * 12)


class Sampler(object):
    """Pick surface positions with probability proportional to a weight.
    Weights live on a fixed lattice in ring coordinates (angle x position
    around the cross-section) and are sampled in two stages (angle, then
    position), so a seed lands features in the same place whatever the mesh
    resolution: explore at 0.25 mm, export at 0.1 mm, same ring."""
    NA, NS = 360, 64

    def __init__(self, B, weight_fn):
        nt, M = B["nt"], B["M"]
        self.rows = []
        self.row_cum = []
        tot = 0.0
        for a in range(self.NA):
            i = int(a * nt / self.NA + 0.5) % nt
            cum = []
            s = 0.0
            for b in range(self.NS):
                j = int(b * M / self.NS + 0.5) % M
                w = weight_fn(i, i * M + j)
                s += w if w > 0.0 else 0.0
                cum.append(s)
            self.rows.append(cum)
            tot += s
            self.row_cum.append(tot)
        self.total = tot
        self.nt, self.M = nt, M

    def pick(self, rng):
        u = rng.random()
        v = rng.random()
        if self.total <= 0.0:
            a = int(u * self.NA)
            b = int(v * self.NS)
        else:
            a = min(bisect.bisect_left(self.row_cum, u * self.total), self.NA - 1)
            row = self.rows[a]
            if row[-1] <= 0.0:
                b = int(v * self.NS)
            else:
                b = min(bisect.bisect_left(row, v * row[-1]), self.NS - 1)
        i = int(a * self.nt / self.NA + 0.5) % self.nt
        j = int(b * self.M / self.NS + 0.5) % self.M
        return i * self.M + j


# --------------------------------------------------------------------------
# STAGE 1   base band + flow
# --------------------------------------------------------------------------
def ring_inner_diameter(P):
    if P["inner_diameter"] > 0:
        return P["inner_diameter"]
    return 11.63 + 0.8128 * P["ring_size"]


def _rbox_sd(x, y, cx, hx, hy, r):
    """signed distance to a rounded box in the section plane"""
    qx = abs(x - cx) - (hx - r)
    qy = abs(y) - (hy - r)
    ox = qx if qx > 0.0 else 0.0
    oy = qy if qy > 0.0 else 0.0
    inside = qx if qx > qy else qy
    if inside > 0.0:
        inside = 0.0
    return math.sqrt(ox * ox + oy * oy) + inside - r


def _ray_iv(ox, oy, dx, dy, cx, hx, hy, r):
    """parameter intervals where the ray o + t d lies inside a rounded box
    (union of two rectangles and four corner discs)"""
    ivs = []
    for (ax, ay) in ((hx, hy - r), (hx - r, hy)):
        t0, t1 = -1e18, 1e18
        ok = True
        for (o, d, c, h) in ((ox, dx, cx, ax), (oy, dy, 0.0, ay)):
            if abs(d) < 1e-12:
                if abs(o - c) > h:
                    ok = False
                    break
                continue
            ta = (c - h - o) / d
            tb = (c + h - o) / d
            if ta > tb:
                ta, tb = tb, ta
            t0 = max(t0, ta)
            t1 = min(t1, tb)
        if ok and t0 <= t1:
            ivs.append((t0, t1))
    if r > 0.0:
        for sx in (-1.0, 1.0):
            for sy in (-1.0, 1.0):
                px = cx + sx * (hx - r) - ox
                py = sy * (hy - r) - oy
                bq = px * dx + py * dy
                disc = bq * bq - (px * px + py * py - r * r)
                if disc >= 0.0:
                    sq = math.sqrt(disc)
                    ivs.append((bq - sq, bq + sq))
    return ivs


def _ray_core(ox, oy, dx, dy, cx, hx, hy, r):
    """(+exit) if the origin is inside the core: distance to leave it along d;
    otherwise (-1, entry distance) or (-1, None) if the ray misses"""
    ivs = _ray_iv(ox, oy, dx, dy, cx, hx, hy, r)
    if any(t0 <= 0.0 <= t1 for (t0, t1) in ivs):
        cur = 0.0
        changed = True
        while changed:
            changed = False
            for (t0, t1) in ivs:
                if t0 <= cur + 1e-9 and t1 > cur + 1e-9:
                    cur = t1
                    changed = True
        return cur, None
    hits = [t0 for (t0, t1) in ivs if t0 >= 0.0]
    return -1.0, (min(hits) if hits else None)


def _square_fade(u):
    """1 over the top, fading out before the sides (u = cos of the angle from the top)"""
    return smoothstep(0.2, 0.9, u)


def _square_extra(P, R_in, Tt, phi):
    """extra wall (mm) that squares off the top at angle phi from the top centre.
    The outer line is pulled toward a squircle that touches the current top,
    so the top stays where it is and its shoulders fill out."""
    sq = P.get("top_square", 0.0)
    u = math.cos(phi)
    if sq <= 0.0 or u <= 0.0:
        return 0.0
    n = 2.0 + 2.5 * sq                       # 2 = circle, higher = squarer
    H = R_in + Tt
    g = (abs(u) ** n + abs(math.sin(phi)) ** n) ** (-1.0 / n)
    want = H * g - R_in                      # wall that would reach the squircle
    # the base profile at phi (same blend as the main loop)
    a_ = u ** max(P["top_focus"], 0.3)
    side_w = 0.5 ** P["top_focus"]
    Ts = P["wall_side"] if P["wall_side"] > 0 else lerp(P["wall_bottom"], Tt, side_w)
    Tp = lerp(Ts, Tt, a_)
    # sqrt: the squaring shows evenly along the slider instead of all at 100
    extra = max(0.0, want - Tp) * math.sqrt(sq) * _square_fade(u)
    return min(extra, 0.75 * Tt * math.sqrt(sq))


def build_base(P):
    I = P["form_intensity"]
    R_in = ring_inner_diameter(P) * 0.5
    res = P["resolution"]
    Tb, Tt = P["wall_bottom"], P["wall_top"]
    Wb, Wt = P["width_bottom"], P["width_top"]
    sq = P.get("top_square", 0.0)
    th_top = math.radians(90.0 + P["mass_angle"])
    sq_extra = [_square_extra(P, R_in, Tt, math.radians(d)) for d in range(0, 91, 3)]
    Tmax = (max(Tb, Tt, P["wall_side"]) + max(sq_extra)) * (1.0 + P["swell"] * I) + 1.0
    Wmax = max(Wb, Wt, P["width_side"]) * (1.0 + P["swell_width"] * I) + 1.0
    nt = _round12(TWO_PI * (R_in + 0.6 * Tmax) / res, 96)
    M = _round12(2.0 * (Tmax + Wmax) * 0.92 / res, 48)
    NV = nt * M
    dth = TWO_PI / nt

    # unit cross-section: outer and inner super-ellipse halves
    n_in = 7.0
    K = 360
    units = {}

    def unit_for(pround):
        n_out = round(2.0 + (1.0 - pround) * 8.0, 1)      # quantized: few distinct shapes
        u_ = units.get(n_out)
        if u_ is None:
            u_ = []
            for k in range(K):
                a = TWO_PI * k / K
                c = math.cos(a)
                s = math.sin(a)
                n = n_out if c >= 0.0 else n_in
                u_.append((math.copysign(abs(c) ** (2.0 / n), c), math.copysign(abs(s) ** (2.0 / n), s)))
            units[n_out] = u_
        return u_

    fseed = P["flow_seed"] + 1000 * P["master_seed"]
    nz = Perlin(fseed + 101)
    ph = Rng(fseed + 77).uniform(0, TWO_PI)
    waves = max(1, int(round(P["flow_waves"])))
    side_w = 0.5 ** P["top_focus"]
    Ts = P["wall_side"] if P["wall_side"] > 0 else lerp(Tb, Tt, side_w)
    Ws = P["width_side"] if P["width_side"] > 0 else lerp(Wb, Wt, side_w)
    dome_mm = P["comfort_fit"] * 0.45
    cutL = P["cut_limit"]
    edge_ramp = max(P["edge_ramp"], 0.01)

    sec = []
    bx = [0.0] * NV
    by = [0.0] * NV
    nx = [0.0] * NV
    ny = [0.0] * NV
    dxl = [0.0] * NV
    dyl = [0.0] * NV
    segd = [0.0] * NV      # distance from each vertex to its section's medial segment
    for i in range(nt):
        th = i * dth
        ct, st = math.cos(th), math.sin(th)
        tw = ((1.0 + math.cos(th - th_top)) * 0.5) ** P["top_focus"]
        bw = ((1.0 - st) * 0.5) ** 1.5                  # 1 at the bottom
        # three-point profile around the ring: bottom -> sides -> top
        # (u = 1 top, 0 at 3 and 9 o'clock, -1 bottom)
        u = math.cos(th - th_top)
        if u >= 0.0:
            a_ = u ** max(P["top_focus"], 0.3)
            Tp = lerp(Ts, Tt, a_)
            Wp = lerp(Ws, Wt, a_)
            calm = lerp(P["side_relief"], 1.0, a_)
        else:
            b_ = (-u) ** 1.2
            Tp = lerp(Ts, Tb, b_)
            Wp = lerp(Ws, Wb, b_)
            calm = lerp(P["side_relief"], 1.0 - P["bottom_calm"], b_)
        # square top: the shoulders fill out toward a flat line over the top
        # and the section there turns boxier (mass 50 -> 70 on the website)
        phi = math.atan2(math.sin(th - th_top), math.cos(th - th_top))
        sq_w = _square_fade(u) * sq
        if sq > 0.0:
            Tp += _square_extra(P, R_in, Tt, abs(phi))
            Wp *= 1.0 + 0.12 * sq_w
        unit = unit_for(P["profile_round"] * (1.0 - 0.8 * sq_w))
        fI = I * calm
        T = Tp * (1.0 + P["swell"] * fI * nz.loop(th, waves, 1.7, 2))
        W = Wp * (1.0 + P["swell_width"] * fI * nz.loop(th, waves, 5.3, 2))
        roll = math.radians(P["roll"]) * fI * nz.loop(th, waves, 9.1, 2)
        zc = P["sway"] * I * (0.7 * math.sin(waves * th + ph) + 0.5 * nz.loop(th, waves, 3.3))
        e_up = P["edge_wobble"] * I * nz.loop(th, 2.5 * waves, 11.1, 2)
        e_dn = P["edge_wobble"] * I * nz.loop(th, 2.5 * waves, 23.7, 2)
        W += e_up + e_dn
        zc += 0.5 * (e_up - e_dn)
        floor_t = P["min_wall"] + (P["min_wall_bottom"] - P["min_wall"]) * bw
        T = max(T, floor_t + INNER_RELIEF + 0.2)
        W = max(W, P["min_width"] + 1.2)
        # a roll that varies with height folds the section once
        # roll * 1.5/T * W/2 >= 1, so keep it safely below that
        rmax = min(0.75, 1.1 * T / W)
        roll = clamp(roll, -rmax, rmax)
        # protected core (rounded box, undeformed section coordinates)
        x_lo = INNER_RELIEF
        x_hi = max(x_lo + floor_t, T - cutL)
        side_allow = clamp(0.15 * W, 0.4, max(0.4, cutL))
        hx = 0.5 * (x_hi - x_lo)
        cx = 0.5 * (x_hi + x_lo)
        rr = min(0.35, 0.3 * hx)
        # full floor guaranteed across the flat part of the core (>= min_width)
        hy = max(W * 0.5 - side_allow, P["min_width"] * 0.5 + rr)
        hy = min(hy, W * 0.5 - 0.15)
        rr = min(rr, 0.45 * hy)
        # section polygon (dome inside, roll of the outer part)
        a = 0.5 * T
        b = 0.5 * W
        dome = min(dome_mm, 0.15 * T)
        pts = []
        for (ux, uy) in unit:
            x = a * (1.0 + ux)
            y = b * uy
            if x < a:
                x += dome * (y / b) ** 2 * ((a - x) / a)
            if roll != 0.0:
                w = smoothstep(0.0, T, x)
                ang = roll * w
                ca, sa = math.cos(ang), math.sin(ang)
                dx = x - a
                x, y = a + dx * ca - y * sa, dx * sa + y * ca
            pts.append((x, y))
        cum = [0.0]
        for k in range(1, K + 1):
            p0 = pts[k - 1]
            p1 = pts[k % K]
            cum.append(cum[-1] + math.hypot(p1[0] - p0[0], p1[1] - p0[1]))
        per = cum[-1]
        rs = []
        kk = 0
        for j in range(M):
            target = per * j / M
            while cum[kk + 1] < target:
                kk += 1
            seg = cum[kk + 1] - cum[kk]
            t = (target - cum[kk]) / seg if seg > 0 else 0.0
            p0 = pts[kk]
            p1 = pts[(kk + 1) % K]
            rs.append((p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t))
        # displacement rays leave the section's medial segment: unlike raw
        # normals they never cross, so deep cuts cannot fold the mesh
        rm = 0.5 * roll
        if W >= T:
            ex, ey, Ls = -math.sin(rm), math.cos(rm), 0.45 * (W - T)
        else:
            ex, ey, Ls = math.cos(rm), math.sin(rm), 0.45 * (T - W)
        base = i * M
        for j in range(M):
            p_prev = rs[j - 1]
            p_next = rs[(j + 1) % M]
            tx = p_next[0] - p_prev[0]
            ty = p_next[1] - p_prev[1]
            L = math.hypot(tx, ty) or 1e-9
            px, py = rs[j]
            bx[base + j] = px
            by[base + j] = py
            nx[base + j] = ty / L
            ny[base + j] = -tx / L
            rx, ry = px - a, py
            sproj = clamp(rx * ex + ry * ey, -Ls, Ls)
            qx, qy = rx - sproj * ex, ry - sproj * ey
            Lq = math.hypot(qx, qy)
            if Lq < 1e-6:
                qx, qy, Lq = ty, -tx, L
            dxl[base + j] = qx / Lq
            dyl[base + j] = qy / Lq
            segd[base + j] = Lq
        sec.append(dict(th=th, c=ct, s=st, tw=tw, bw=bw, calm=calm, T=T, W=W, zc=zc, dome=dome,
                        roll=roll, floor=floor_t, cx=cx, hx=hx, hy=hy, rr=rr, per=per))

    # 3D base positions, masks and the inward-travel limit of every vertex
    X = [0.0] * NV
    Y = [0.0] * NV
    Z = [0.0] * NV
    mmask = [0.0] * NV
    lim = [0.0] * NV
    area = [0.0] * NV
    for i in range(nt):
        S = sec[i]
        ct, st, zc = S["c"], S["s"], S["zc"]
        cx, hx, hy, rr = S["cx"], S["hx"], S["hy"], S["rr"]
        T = S["T"]
        a = 0.5 * T
        roll = S["roll"]
        sv = S["per"] / M

        # the core stays square to the bore (radial wall is what matters);
        # where the rolled band would cut into it, the band yields

        base = i * M
        for j in range(M):
            k = base + j
            x = bx[k]
            y = by[k]
            r = R_in + x
            X[k] = r * ct
            Y[k] = y + zc
            Z[k] = r * st
            # 0 on the bore; the form fades in over edge_ramp above the inner
            # edge, so the outside flows into the bore without a shelf
            mmask[k] = smoothstep(-0.65, 0.0, nx[k]) * smoothstep(0.1, 0.1 + edge_ramp, x)
            area[k] = r * dth * sv
            if mmask[k] <= 0.0:
                lim[k] = 0.0          # bore never moves: no limit needed
                continue
            ddx, ddy = dxl[k], dyl[k]
            ex, ent = _ray_core(x, y, -ddx, -ddy, cx, hx, hy, rr)
            if ex >= 0.0:
                # base surface lies inside the core: it must be pushed out
                ex2, _e = _ray_core(x, y, ddx, ddy, cx, hx, hy, rr)
                lim[k] = -ex2 if nx[k] > -0.3 else 0.0
            else:
                lim[k] = cutL if ent is None else min(ent, cutL)
            # never travel past the medial segment (rays would cross there)
            lim[k] = min(lim[k], max(0.0, 0.85 * segd[k] - 0.05))
    return dict(R_in=R_in, nt=nt, M=M, NV=NV, dth=dth, sec=sec,
                bx=bx, by=by, nx=nx, ny=ny, dx=dxl, dy=dyl, X=X, Y=Y, Z=Z,
                mmask=mmask, lim=lim, area=area)


# --------------------------------------------------------------------------
# STAGE 2   form (one displacement value D per vertex)
# --------------------------------------------------------------------------
def _weights(B, bias, outer_only=False, outward=0.0):
    """placement weights: surface area, outer/side faces only, optional top bias"""
    sec, mm, nx, bxl, R_in = B["sec"], B["mmask"], B["nx"], B["bx"], B["R_in"]

    def fn(i, k):
        S = sec[i]
        w = (R_in + bxl[k]) * S["per"] * mm[k]
        w *= lerp(1.0, 3.0 * S["tw"] + 0.02, bias) * S["calm"]
        if outer_only:
            w *= smoothstep(0.5, 0.9, nx[k])
        elif outward > 0.0:
            w *= lerp(1.0, smoothstep(-0.1, 0.5, nx[k]), outward)
            # and away from the thin bottom of the shank, where the safety
            # floor would flatten a cut into a boxy notch
            w *= 1.0 - smoothstep(0.25, 0.45, S["bw"]) * outward
        return w
    return Sampler(B, fn)


def _n3(B, k):
    S = B["sec"][k // B["M"]]
    return (B["nx"][k] * S["c"], B["ny"][k], B["nx"][k] * S["s"])


def _d3(B, k):
    S = B["sec"][k // B["M"]]
    return (B["dx"][k] * S["c"], B["dy"][k], B["dx"][k] * S["s"])


def _p3(B, D, k, OX=None, OY=None):
    """current 3D position of vertex k"""
    S = B["sec"][k // B["M"]]
    x = B["bx"][k] + D[k] * B["dx"][k]
    y = B["by"][k] + D[k] * B["dy"][k]
    if OX is not None:
        x += OX[k]
        y += OY[k]
    r = B["R_in"] + x
    return (r * S["c"], y + S["zc"], r * S["s"])


def _core_sd(S, x, y):
    """signed distance of a section point to the protected core"""
    return _rbox_sd(x, y, S["cx"], S["hx"], S["hy"], S["rr"])


def _window(B, k0, reach):
    """grid rows within reach (mm) of vertex k0, with a fade factor"""
    nt = B["nt"]
    i0 = k0 // B["M"]
    r = B["R_in"] + max(B["bx"][k0], 0.5)
    w = min(nt // 2 - 1, int(reach / (r * B["dth"])) + 2)
    rows = []
    for di in range(-w, w + 1):
        rows.append(((i0 + di) % nt, smoothstep(w, 0.7 * w, abs(di))))
    return rows


def _floor(B, D):
    """keep the form outside the protected core while it is being built"""
    lim = B["lim"]
    for k in _xr(B["NV"]):
        if D[k] < -lim[k]:
            D[k] = -lim[k]


def _surf_normal(B, D, k, OX=None, OY=None, span=0.6):
    """normal of the current surface at vertex k, measured over +-span mm
    (a fixed distance, so it does not change with mesh resolution)"""
    nt, M = B["nt"], B["M"]
    i, j = k // M, k % M
    S = B["sec"][i]
    di = max(1, int(round(span / ((B["R_in"] + B["bx"][k]) * B["dth"]))))
    dj = max(1, int(round(span / (S["per"] / M))))
    a = _p3(B, D, ((i + di) % nt) * M + j, OX, OY)
    b = _p3(B, D, ((i - di) % nt) * M + j, OX, OY)
    c = _p3(B, D, i * M + (j + dj) % M, OX, OY)
    d = _p3(B, D, i * M + (j - dj) % M, OX, OY)
    n = v_norm(v_cross((a[0] - b[0], a[1] - b[1], a[2] - b[2]), (c[0] - d[0], c[1] - d[1], c[2] - d[2])))
    if v_dot(n, _n3(B, k)) < 0.0:
        n = (-n[0], -n[1], -n[2])
    return n


def form_lumps_strands(P, B, D):
    I = P["form_intensity"]
    la, sa = P["lump_amp"], P["strand_amp"]
    if (la <= 0 and sa <= 0) or I <= 0:
        return
    nt, M = B["nt"], B["M"]
    X, Y, Z, mm, sec = B["X"], B["Y"], B["Z"], B["mmask"], B["sec"]
    nz = Perlin(P["lump_seed"] + 1000 * P["master_seed"] + 3)
    sc = 1.0 / max(P["lump_scale"], 0.1)
    octv = max(1, int(round(P["lump_octaves"])))
    warp, ridge = P["lump_warp"], P["lump_ridge"]
    wander = P["strand_wander"]
    finest = P["lump_scale"] / (2.0 ** (octv - 1))
    si = _pick_stride(0.18 * finest, P["resolution"])

    def fn(i, j):
        k = i * M + j
        x = X[k] * sc
        y = Y[k] * sc
        z = Z[k] * sc
        w1 = nz.noise(x * 0.5 + 31.7, y * 0.5 + 3.1, z * 0.5 + 7.7)
        if warp > 0:
            w2 = nz.noise(x * 0.5 + 13.3, y * 0.5 + 41.9, z * 0.5 + 2.3)
            w3 = nz.noise(x * 0.5 + 5.9, y * 0.5 + 17.2, z * 0.5 + 29.1)
            x += warp * 1.6 * w1
            y += warp * 1.6 * w2
            z += warp * 1.6 * w3
        n = clamp(nz.fbm(x, y, z, octv) / 0.5, -1.0, 1.0)
        v = lerp(0.5 + 0.5 * n, (1.0 - abs(n)) ** 2, ridge)
        return (v, w1)

    lump, wph = coarse_fields(nt, M, si, si, fn, 2)
    lc = P["lump_center"]
    turns = int(round(P["strand_turns"]))
    cnt = max(1, int(round(P["strand_count"])))
    sharp = P["strand_sharp"]
    skew = P["strand_skew"]
    rise = 1.0 - 0.85 * skew          # fraction of the period spent rising
    for i in range(nt):
        base = i * M
        th_part = turns * i / nt
        f = I * sec[i]["calm"]
        for j in range(M):
            k = base + j
            if mm[k] <= 0.0:
                continue
            d = la * (lump[k] - lc)
            if sa > 0:
                ph_ = cnt * j / M - th_part + 0.48 * wander * wph[k]
                ph_ -= math.floor(ph_)
                # asymmetric fold: slow rise, quicker fall (crease when skewed)
                if ph_ < rise:
                    g = smoothstep(0.0, 1.0, ph_ / rise)
                else:
                    g = 1.0 - smoothstep(0.0, 1.0, (ph_ - rise) / (1.0 - rise))
                d += sa * g ** sharp
            D[k] = d * f * mm[k]


def form_shards(P, B, D):
    I = P["form_intensity"]
    sdp, cov = P["shard_depth"], P["shard_coverage"]
    if sdp <= 0 or cov <= 0 or I <= 0:
        return
    nt, M, sec, mm = B["nt"], B["M"], B["sec"], B["mmask"]
    X, Y, Z = B["X"], B["Y"], B["Z"]
    wl = Worley(P["shard_seed"] + 1000 * P["master_seed"] + 9)
    isz = 1.0 / max(P["shard_size"], 0.2)
    # border blend never narrower than ~2 grid cells (anti-aliasing)
    # border blend: a fixed width in mm (not tied to the grid), so shards are as
    # crisp in the live view as in the STL
    bl = max(P["shard_blend"] * 0.5, SHARD_EDGE_MM * isz)

    def cellh(c, x, y, z):
        if c[6] >= cov:
            return 0.0
        ang = TWO_PI * c[3]
        gz = 2.0 * c[4] - 1.0
        rxy = math.sqrt(max(0.0, 1.0 - gz * gz))
        d = (x - c[0]) * rxy * math.cos(ang) + (y - c[1]) * rxy * math.sin(ang) + (z - c[2]) * gz
        return clamp(0.35 + 0.6 * c[5] + 0.9 * d, 0.0, 1.0)

    for i in range(nt):
        f = sdp * I * sec[i]["calm"]
        base = i * M
        for j in range(M):
            k = base + j
            if mm[k] <= 0.01:
                continue
            x = X[k] * isz
            y = Y[k] * isz
            z = Z[k] * isz
            c1, c2, border = wl.query(x, y, z)
            h1 = cellh(c1, x, y, z)
            h2 = cellh(c2, x, y, z)
            h = h2 + (h1 - h2) * (0.5 + 0.5 * smoothstep(0.0, bl, border))
            D[k] -= f * h * mm[k]


def form_terrace(P, B, D):
    step = P["terrace_step"] * min(1.0, P["form_intensity"])
    if step <= 0.01:
        return
    soft = clamp(max(P["terrace_soft"], 2.0 * P["resolution"] / step), 0.02, 1.0)
    mm = B["mmask"]
    for k in _xr(B["NV"]):
        if mm[k] <= 0.0:
            continue
        d = D[k] / step
        fl = math.floor(d)
        D[k] = lerp(D[k], step * (fl + smoothstep(1.0 - soft, 1.0, d - fl)), mm[k])


def _clip(poly, a, b, c):
    """clip a convex 2D polygon to the half-plane  a*x + b*y + c <= 0"""
    out = []
    n = len(poly)
    for idx in range(n):
        P0 = poly[idx]
        Q0 = poly[(idx + 1) % n]
        gp = a * P0[0] + b * P0[1] + c
        gq = a * Q0[0] + b * Q0[1] + c
        if gp <= 0.0:
            out.append(P0)
        if (gp <= 0.0) != (gq <= 0.0):
            t = gp / (gp - gq)
            out.append((P0[0] + (Q0[0] - P0[0]) * t, P0[1] + (Q0[1] - P0[1]) * t))
    return out


def _inside_poly(px, py, xs, ys):
    """even-odd point in polygon"""
    n = len(xs)
    ins = False
    j = n - 1
    for i in range(n):
        yi, yj = ys[i], ys[j]
        if (yi > py) != (yj > py):
            xc = xs[i] + (py - yi) * (xs[j] - xs[i]) / (yj - yi)
            if px < xc:
                ins = not ins
        j = i
    return ins


def _polyline_at(pts, cum, t):
    q = bisect.bisect_right(cum, t) - 1
    q = max(0, min(q, len(pts) - 2))
    seg = cum[q + 1] - cum[q]
    f = (t - cum[q]) / seg if seg > 1e-12 else 0.0
    return (pts[q][0] + (pts[q + 1][0] - pts[q][0]) * f,
            pts[q][1] + (pts[q + 1][1] - pts[q][1]) * f)


def _polyline_project(pts, cum, x, y):
    best, bt = 1e18, 0.0
    for q in range(len(pts) - 1):
        ax_, ay_ = pts[q]
        ex_, ey_ = pts[q + 1][0] - ax_, pts[q + 1][1] - ay_
        L2 = ex_ * ex_ + ey_ * ey_
        f = clamp(((x - ax_) * ex_ + (y - ay_) * ey_) / L2, 0.0, 1.0) if L2 > 1e-12 else 0.0
        dx_, dy_ = ax_ + ex_ * f - x, ay_ + ey_ * f - y
        d = dx_ * dx_ + dy_ * dy_
        if d < best:
            best, bt = d, cum[q] + f * (cum[q + 1] - cum[q])
    return bt


def _cut_spec(P, B, D, OX, OY, rng, smp):
    """one chisel cut, described in 3D:
       main face  - the chisel plane, optionally a wedge (deepens along the stroke)
                    and rolled sideways
       end walls  - front / back stops across the stroke (steep or ramped)
       side walls - limit the width, converging toward the start when tapered
    The removed solid is the intersection of these half-spaces."""
    I = P["form_intensity"]
    M, sec = B["M"], B["sec"]
    k0 = smp.pick(rng)
    i0 = k0 // M
    n0 = _surf_normal(B, D, k0, OX, OY, span=0.8)
    p0 = _p3(B, D, k0, OX, OY)
    S = sec[i0]
    t_ring = (-S["s"], 0.0, S["c"])
    d_ = v_dot(t_ring, n0)
    e1 = v_norm((t_ring[0] - d_ * n0[0], t_ring[1] - d_ * n0[1], t_ring[2] - d_ * n0[2]))
    e2 = v_cross(n0, e1)
    phi = math.radians(P["cut_angle"] + P["cut_angle_var"] * rng.uniform(-1.0, 1.0))
    if rng.random() < 0.5:
        phi += math.pi                                   # chisel from the other side
    sdir = v_norm((e1[0] * math.cos(phi) + e2[0] * math.sin(phi),
                   e1[1] * math.cos(phi) + e2[1] * math.sin(phi),
                   e1[2] * math.cos(phi) + e2[2] * math.sin(phi)))
    L = P["cut_length"] * rng.uniform(0.7, 1.3)
    W = P["cut_width"] * rng.uniform(0.75, 1.25)
    depth = P["cut_depth"] * I * rng.uniform(0.6, 1.3) * S["calm"]
    wedge = P["cut_wedge"] * rng.uniform(0.6, 1.0)
    beta = math.atan(depth * wedge / (0.5 * L))
    nc = v_norm((n0[0] * math.cos(beta) + sdir[0] * math.sin(beta),
                 n0[1] * math.cos(beta) + sdir[1] * math.sin(beta),
                 n0[2] * math.cos(beta) + sdir[2] * math.sin(beta)))
    roll = math.radians(P["cut_tilt"]) * rng.uniform(-1.0, 1.0)
    if roll != 0.0:
        nc = v_norm(v_rot(nc, sdir, roll))
    O = (p0[0] - depth * n0[0], p0[1] - depth * n0[1], p0[2] - depth * n0[2])
    return dict(p0=p0, n0=n0, s=sdir, u=v_cross(n0, sdir), O=O, nc=nc, L=L, W=W,
                taper=P["cut_taper"] * rng.uniform(0.6, 1.0), depth=depth, wedge=wedge, k0=k0)


def _cut_bridges(specs, merge):
    """cuts that almost touch leave a thin fin between them: bridge them with
    an extra cut whose plane is the average of the two"""
    out = []
    if merge <= 0.0:
        return out
    n = len(specs)
    for a in range(n):
        for b in range(a + 1, n):
            A, Bc = specs[a], specs[b]
            if v_dot(A["nc"], Bc["nc"]) < 0.4:
                continue
            nn = v_norm((A["n0"][0] + Bc["n0"][0], A["n0"][1] + Bc["n0"][1], A["n0"][2] + Bc["n0"][2]))
            d = (Bc["p0"][0] - A["p0"][0], Bc["p0"][1] - A["p0"][1], Bc["p0"][2] - A["p0"][2])
            dn = v_dot(d, nn)
            dt = (d[0] - dn * nn[0], d[1] - dn * nn[1], d[2] - dn * nn[2])
            dist = math.sqrt(v_dot(dt, dt))
            if dist < 1e-6:
                continue
            dirv = (dt[0] / dist, dt[1] / dist, dt[2] / dist)

            def ext(C):
                return abs(v_dot(dirv, C["s"])) * 0.5 * C["L"] + abs(v_dot(dirv, C["u"])) * 0.5 * C["W"]
            ea, eb = ext(A), ext(Bc)
            gap = dist - ea - eb
            if gap >= merge or gap < -0.6 * min(ea, eb):
                continue
            mid = lambda p, q: (0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1]), 0.5 * (p[2] + q[2]))
            out.append(dict(p0=mid(A["p0"], Bc["p0"]), n0=nn, s=dirv, u=v_cross(nn, dirv),
                            O=mid(A["O"], Bc["O"]),
                            nc=v_norm((A["nc"][0] + Bc["nc"][0], A["nc"][1] + Bc["nc"][1],
                                       A["nc"][2] + Bc["nc"][2])),
                            L=dist, W=0.8 * min(A["W"], Bc["W"]), taper=0.0,
                            depth=0.5 * (A["depth"] + Bc["depth"]), wedge=0.0,
                            k0=A["k0"] if ea > eb else Bc["k0"]))
    return out


def _apply_cut(P, B, D, OX, OY, C, PL=None):
    """exact 2D boolean in every cross-section the cut touches.
    The cut solid meets a section as a convex polygon; each run of outline
    vertices inside it is moved onto the polygon's boundary (the part that
    lies inside the material). Order is kept, so nothing folds. The chisel
    plane is lowered where needed so it never enters the protected core."""
    nt, M, sec, mm = B["nt"], B["M"], B["sec"], B["mmask"]
    bxl, byl, dxl, dyl, R_in = B["bx"], B["by"], B["dx"], B["dy"], B["R_in"]
    ta = math.tan(math.radians(lerp(60.0, 6.0, clamp(P["cut_stop"], 0.0, 1.0))))
    # anti-aliasing: a wall must span ~1.5 grid cells sideways, otherwise walls
    # running diagonally across the grid turn into stair steps
    ta = max(ta, 1.5 * P["resolution"] / max(0.3, C["depth"] * (1.0 + C["wedge"])))
    p0, n0, sd, u, O, nc = C["p0"], C["n0"], C["s"], C["u"], C["O"], C["nc"]
    L, W, tp = C["L"], C["W"], C["taper"]
    hw0 = 0.5 * W * (1.0 - 0.5 * tp)
    kk = W * tp / (2.0 * L)
    planes = [((-nc[0], -nc[1], -nc[2]), -v_dot(nc, O))]          # main face first
    for (N, extra) in (((sd[0] - ta * n0[0], sd[1] - ta * n0[1], sd[2] - ta * n0[2]), 0.5 * L),
                       ((-sd[0] - ta * n0[0], -sd[1] - ta * n0[1], -sd[2] - ta * n0[2]), 0.5 * L),
                       ((u[0] - kk * sd[0] - ta * n0[0], u[1] - kk * sd[1] - ta * n0[1],
                         u[2] - kk * sd[2] - ta * n0[2]), hw0),
                       ((-u[0] - kk * sd[0] - ta * n0[0], -u[1] - kk * sd[1] - ta * n0[1],
                         -u[2] - kk * sd[2] - ta * n0[2]), hw0)):
        planes.append((N, v_dot(N, p0) + extra))
    hmax = 2.0 * C["depth"] * (1.0 + C["wedge"]) + 3.0
    reach = math.hypot(0.5 * L + ta * hmax, 0.5 * W + ta * hmax) + 1.0
    i0 = C["k0"] // M
    w_rows = min(nt // 2 - 1, int(reach / (R_in * B["dth"])) + 2)
    margin = 0.02
    new_prev = {}
    for di in range(-w_rows, w_rows + 1):
        i = (i0 + di) % nt
        S = sec[i]
        ct, st, zc = S["c"], S["s"], S["zc"]
        prev_corner, new_prev = new_prev, {}       # corners of the previous section
        lines = []
        for (N, o) in planes:
            a = N[0] * ct + N[2] * st
            b = N[1]
            lines.append([a, b, a * R_in + b * zc - o])
        base = i * M
        xs = [0.0] * M
        ys = [0.0] * M
        for j in range(M):
            k = base + j
            xs[j] = bxl[k] + D[k] * dxl[k] + OX[k]
            ys[j] = byl[k] + D[k] * dyl[k] + OY[k]
        # keep the protected core and the bore strictly below the chisel plane
        a, b = lines[0][0], lines[0][1]
        rate = math.hypot(a, b)
        hx_, hy_ = S["hx"] - S["rr"], S["hy"] - S["rr"]
        minc = min(a * (S["cx"] + sx_ * hx_) + b * sy_ * hy_ for sx_ in (-1, 1) for sy_ in (-1, 1))
        need = S["rr"] * rate - minc + margin * rate + 1e-7
        for j in range(M):
            if mm[base + j] < 0.5:
                v = -(a * xs[j] + b * ys[j]) + margin * rate + 1e-7
                if v > need:
                    need = v
        if lines[0][2] < need:
            lines[0][2] = need
        poly = [(-3.0, -40.0), (40.0, -40.0), (40.0, 40.0), (-3.0, 40.0)]
        for (a, b, c) in lines:
            poly = _clip(poly, a, b, c)
            if len(poly) < 3:
                break
        if len(poly) < 3:
            continue
        G = [[a * xs[j] + b * ys[j] + c for (a, b, c) in lines] for j in range(M)]
        inside = [max(g) < -1e-9 for g in G]
        if not any(inside) or all(inside):
            continue
        # polygon perimeter parameterisation
        npoly = len(poly)
        pcum = [0.0]
        for q in range(npoly):
            A_ = poly[q]
            B_ = poly[(q + 1) % npoly]
            pcum.append(pcum[-1] + math.hypot(B_[0] - A_[0], B_[1] - A_[1]))
        per = pcum[-1]
        if per < 1e-9:
            continue

        def perim_param(x, y):
            best, bt = 1e18, 0.0
            for q in range(npoly):
                ax_, ay_ = poly[q]
                bx_, by_ = poly[(q + 1) % npoly]
                ex_, ey_ = bx_ - ax_, by_ - ay_
                L2 = ex_ * ex_ + ey_ * ey_
                f = clamp(((x - ax_) * ex_ + (y - ay_) * ey_) / L2, 0.0, 1.0) if L2 > 1e-12 else 0.0
                d2 = (ax_ + ex_ * f - x) ** 2 + (ay_ + ey_ * f - y) ** 2
                if d2 < best:
                    best, bt = d2, pcum[q] + f * (pcum[q + 1] - pcum[q])
            return bt

        def arc(sa, sb, forward):
            """points along the polygon boundary from param sa to sb"""
            pts = [_polyline_at(poly + [poly[0]], pcum, sa)]
            corners = []
            if forward:
                span = (sb - sa) % per
                for q in range(npoly):
                    dq = (pcum[q] - sa) % per
                    if 1e-9 < dq < span - 1e-9:
                        corners.append((dq, poly[q]))
            else:
                span = (sa - sb) % per
                for q in range(npoly):
                    dq = (sa - pcum[q]) % per
                    if 1e-9 < dq < span - 1e-9:
                        corners.append((dq, poly[q]))
            corners.sort()
            pts += [c[1] for c in corners]
            pts.append(_polyline_at(poly + [poly[0]], pcum, sb))
            return pts

        start_j = inside.index(False)
        j = (start_j + 1) % M
        steps = 0
        while steps < M:
            if not inside[j]:
                j = (j + 1) % M
                steps += 1
                continue
            run = []
            while inside[j] and steps < M:
                run.append(j)
                j = (j + 1) % M
                steps += 1
            jp = (run[0] - 1) % M
            jn = j
            # entry (Cyrus-Beck) and exit points on the cut polygon
            g0, g1 = G[jp], G[run[0]]
            t_in = 0.0
            for q in range(len(lines)):
                if g0[q] > 0.0:
                    t_in = max(t_in, g0[q] / (g0[q] - g1[q]))
            Ax = xs[jp] + (xs[run[0]] - xs[jp]) * t_in
            Ay = ys[jp] + (ys[run[0]] - ys[jp]) * t_in
            g0, g1 = G[run[-1]], G[jn]
            t_out = 1.0
            for q in range(len(lines)):
                if g1[q] > 0.0:
                    t_out = min(t_out, -g0[q] / (g1[q] - g0[q]))
            Bx_ = xs[run[-1]] + (xs[jn] - xs[run[-1]]) * t_out
            By_ = ys[run[-1]] + (ys[jn] - ys[run[-1]]) * t_out
            sa = perim_param(Ax, Ay)
            sb = perim_param(Bx_, By_)
            best_pts, best_score = None, -1.0
            for fwd in (True, False):
                pts = arc(sa, sb, fwd)
                cum = [0.0]
                for q in range(1, len(pts)):
                    cum.append(cum[-1] + math.hypot(pts[q][0] - pts[q - 1][0], pts[q][1] - pts[q - 1][1]))
                score = 0.0
                for f in (0.2, 0.4, 0.6, 0.8):
                    qx, qy = _polyline_at(pts, cum, f * cum[-1])
                    if _inside_poly(qx, qy, xs, ys):
                        score += 1.0
                score -= 1e-3 * cum[-1]
                if score > best_score:
                    best_score, best_pts, best_cum = score, pts, cum
            pts, cum = best_pts, best_cum
            tot = cum[-1]
            if tot < 1e-9:
                continue
            n_r = len(run)
            proj = [_polyline_project(pts, cum, xs[q], ys[q]) / tot for q in run]
            opts = [(Ax, Ay)] + [(xs[q], ys[q]) for q in run] + [(Bx_, By_)]
            arcs = [math.hypot(opts[q][0] - opts[q - 1][0], opts[q][1] - opts[q - 1][1])
                    for q in range(1, n_r + 2)]
            atot = sum(arcs) or 1e-12
            # blend of projection (keeps vertices in place) and arc-length share
            # (consistent spacing between neighbouring sections -> no striations)
            acum = 0.0
            afr = []
            for q in range(n_r):
                acum += arcs[q]
                afr.append(acum / atot)
            proj = [lerp(proj[q], afr[q], CUT_ARC_BLEND) for q in range(n_r)]
            pv = [0.0] + proj + [1.0]
            inc = [max(pv[q + 1] - pv[q], 0.25 * arcs[q] / atot) for q in range(n_r + 1)]
            itot = sum(inc) or 1e-12
            fr = []
            acc = 0.0
            for q in range(n_r):
                acc += inc[q]
                fr.append(acc / itot)
            # every corner gets its own vertex, the rest are spread evenly over
            # each face in proportion to its length: corners are then always
            # on a vertex, in every section, so the edges stay straight
            # The rim (where the cut leaves the uncut surface, at both ends of
            # the run) and every corner get their own vertex; the rest are spread
            # evenly over each face. Rims and corners then sit on a vertex in
            # every section, so the crest of each wall stays straight.
            ncor = len(pts) - 2
            corners_done = False
            if CUT_CORNERS and n_r >= ncor + 3:
                # which vertex (0 .. n_r-1) each corner goes to: 0 and n_r-1 are the rims
                pos = [0]
                for q in range(1, ncor + 1):
                    pos.append(int(round(1 + (n_r - 3) * cum[q] / tot)) if n_r > 3 else q)
                pos.append(n_r - 1)
                # keep each corner within one vertex of where it sat in the previous
                # section: then a mesh edge (or quad diagonal) always joins them and
                # the crease is straight, even when it crosses the sections steeply
                keys = []
                for q in range(1, ncor + 1):
                    cx_, cy_ = pts[q]
                    key = frozenset(li for li, (a, b, c) in enumerate(lines)
                                    if abs(a * cx_ + b * cy_ + c) < 1e-6 * (math.hypot(a, b) + 1e-12) + 1e-9)
                    keys.append(key)
                    pj = prev_corner.get(key)
                    if pj is not None and key:
                        r_ = (pj - run[0]) % M
                        if 0 < r_ < n_r - 1:
                            pos[q] = max(r_ - 1, min(r_ + 1, pos[q]))
                for q in range(1, ncor + 1):                    # strictly increasing,
                    pos[q] = max(pos[q], pos[q - 1] + 1)       # one vertex per corner
                for q in range(ncor, 0, -1):
                    pos[q] = min(pos[q], pos[q + 1] - 1)
                if all(pos[q] < pos[q + 1] for q in range(ncor + 1)) and pos[1 if ncor else 0] >= (1 if ncor else 0):
                    fr = [0.0] * n_r
                    for q in range(ncor + 1):                  # even spacing between anchors
                        a_, b_ = pos[q], pos[q + 1]
                        fa, fb = cum[q] / tot, cum[q + 1] / tot
                        for t_ in range(a_, b_ + 1):
                            fr[t_] = fa + (fb - fa) * (t_ - a_) / (b_ - a_)
                    for q in range(1, ncor + 1):
                        if keys[q - 1]:
                            new_prev[keys[q - 1]] = run[pos[q]]
                    corners_done = True
            # (otherwise) snap the nearest vertex onto each polygon corner
            for q in (range(1, len(pts) - 1) if CUT_SNAP and not corners_done else ()):
                pc = cum[q] / tot
                idx = min(range(n_r), key=lambda r_: abs(fr[r_] - pc))
                lo_ = fr[idx - 1] if idx > 0 else 0.0
                hi_ = fr[idx + 1] if idx < n_r - 1 else 1.0
                if lo_ < pc < hi_:
                    fr[idx] = pc
            for idx, q in enumerate(run):
                nxp, nyp = _polyline_at(pts, cum, fr[idx] * tot)
                k = base + q
                OX[k] += nxp - xs[q]
                OY[k] += nyp - ys[q]
                if PL is not None:
                    # which faces of the cut this vertex now sits on (1 = face, 2 = corner)
                    on = []
                    for (a, b, c) in lines:
                        h = math.hypot(a, b)
                        if h > 1e-12 and abs(a * nxp + b * nyp + c) < 1e-6 * h + 1e-9:
                            on.append((a / h, b / h, c / h))
                    PL[k] = on


def form_cuts(P, B, D, OX, OY, PL=None):
    I = P["form_intensity"]
    nc = int(round(P["cut_count"]))
    if nc <= 0 or P["cut_depth"] <= 0 or I <= 0:
        return
    rng = Rng(P["cut_seed"] + 1000 * P["master_seed"] + 7)
    # keep chisel cuts on the outer / upper side surfaces: a cut that lands
    # low on a side face makes a small boxy pocket next to the bore
    smp = _weights(B, P["cut_top_bias"], outward=1.0)
    # all cuts are planned on the uncut surface, then bridged, then applied
    specs = [_cut_spec(P, B, D, OX, OY, rng, smp) for _ in range(nc)]
    specs += _cut_bridges(specs, P["cut_merge"])
    for C in specs:
        _apply_cut(P, B, D, OX, OY, C, PL)


def build_organic(P, B):
    D = [0.0] * B["NV"]
    form_lumps_strands(P, B, D)
    form_shards(P, B, D)
    form_terrace(P, B, D)
    # shard borders and terrace steps are steep: where the surface jumps a lot
    # between neighbouring sections, smooth out the section-to-section teeth
    nt, M = B["nt"], B["M"]
    thr = 1.2 * P["resolution"]
    # steep across the sections, or steep within a section (walls that run along
    # the band: their crest drifts from section to section and reads as flutes)
    steep = [abs(D[((k // M + 1) % nt) * M + k % M] - D[((k // M - 1) % nt) * M + k % M]) > thr or
             abs(D[(k // M) * M + (k % M + 1) % M] - D[(k // M) * M + (k % M - 1) % M]) > 1.2 * thr
             for k in range(B["NV"])]
    _dezigzag(B, (D,), steep, passes=2)
    _floor(B, D)
    return D


def build_cuts(P, B, D):
    OX = [0.0] * B["NV"]
    OY = [0.0] * B["NV"]
    PL = {}
    form_cuts(P, B, D, OX, OY, PL)
    moved = [abs(OX[k]) + abs(OY[k]) > 1e-9 for k in range(B["NV"])]
    _dezigzag(B, (OX, OY), moved)
    return (OX, OY)


EDGE_ROUND = True     # tiny round-over on cut edges so they can't stair-step on the grid
ER_PASSES = 6         # rounding used only to read the edge directions
ER_ALONG = 4          # smoothing passes along each edge (removes the steps, keeps it crisp; 0 = old full rounding)
ER_BEVEL = 2          # light all-direction rounding on top: higher = softer edges
ER_DIRS = ((1, 0), (0, 1), (1, 1), (1, -1), (1, 2), (2, 1), (1, -2), (2, -1))
ER_STEEP = 0.35       # how sharply the outline must turn (x grid size) to count as an edge


def _round_edges(P, B, X, Y, OX, OY):
    """A perfectly sharp edge can only follow the mesh grid where it runs along
    grid lines; anywhere else it becomes a staircase one grid cell high. That is
    real geometry (it would print), not shading. Rounding each sharp edge over
    about one grid cell removes the staircase. Runs on the final section
    positions X, Y, on the cut area and wherever the surface is steep (shard and
    terrace walls): Taubin smoothing (shrink, then inflate) with the 4 grid
    neighbours. Points on a flat face stay on that face, only creases round
    over, and the overall shape and wall thickness don't shrink."""
    if not EDGE_ROUND:
        return
    nt, M, NV = B["nt"], B["M"], B["NV"]
    thr = ER_STEEP * P["resolution"]
    act = [False] * NV
    for k in range(NV):
        i, j = k // M, k % M
        n4 = (((i + 1) % nt) * M + j, ((i - 1) % nt) * M + j, i * M + (j + 1) % M, i * M + (j - 1) % M)
        sharp = abs(OX[k]) + abs(OY[k]) > 1e-9
        if not sharp:
            # steep: the outline turns sharply here (second difference across the grid)
            for (a_, b_) in ((n4[0], n4[1]), (n4[2], n4[3])):
                ex = X[a_] + X[b_] - 2.0 * X[k]
                ey = Y[a_] + Y[b_] - 2.0 * Y[k]
                if ex * ex + ey * ey > thr * thr:
                    sharp = True
                    break
        if sharp:
            act[k] = True
            for kk in n4:
                act[kk] = True
    ks = [k for k in range(NV) if act[k]]
    nb = []
    for k in ks:
        i, j = k // M, k % M
        nb.append((((i + 1) % nt) * M + j, ((i - 1) % nt) * M + j, i * M + (j + 1) % M, i * M + (j - 1) % M))
    def round_all(X, Y, passes):                 # same amount of smoothing in every direction
        for _ in range(passes):
            for lam in (0.5, -0.53):
                ux = [X[k] + lam * (0.25 * (X[a] + X[b] + X[c] + X[d]) - X[k]) for k, (a, b, c, d) in zip(ks, nb)]
                uy = [Y[k] + lam * (0.25 * (Y[a] + Y[b] + Y[c] + Y[d]) - Y[k]) for k, (a, b, c, d) in zip(ks, nb)]
                for k, x, y in zip(ks, ux, uy):
                    X[k] = x
                    Y[k] = y

    if not ER_ALONG:
        round_all(X, Y, ER_PASSES)
        return
    # 1. A rounded copy, used only to read which way each edge runs (on the
    #    original the staircase hides it).
    SX, SY = X[:], Y[:]
    round_all(SX, SY, ER_PASSES)
    # 2. At each vertex, the grid direction in which the surface bends least is
    #    the direction the edge runs. Knight-move directions (1 section, 2 rows)
    #    catch edges that cross the sections steeply.
    pairs = []
    for k in ks:
        i, j = k // M, k % M
        best, bp = 1e30, None
        for (di, dj) in ER_DIRS:
            a = ((i + di) % nt) * M + (j + dj) % M
            b = ((i - di) % nt) * M + (j - dj) % M
            ex, ey = SX[a] + SX[b] - 2.0 * SX[k], SY[a] + SY[b] - 2.0 * SY[k]
            cx, cy = SX[a] - SX[b], SY[a] - SY[b]
            c2 = cx * cx + cy * cy
            if c2 < 1e-12:
                continue
            bend = (ex * ex + ey * ey) / (c2 * c2)  # (curvature along this direction)^2
            if bend < best:
                best, bp = bend, (a, b)
        pairs.append(bp)
    # 3. Smooth the ORIGINAL sharp surface only along each edge: the staircase
    #    (an error along the edge) goes, the crisp profile across the edge stays.
    for _ in range(ER_ALONG):
        for lam in (0.5, -0.53):
            ux = [X[k] + lam * (0.5 * (X[p[0]] + X[p[1]]) - X[k]) if p else X[k] for k, p in zip(ks, pairs)]
            uy = [Y[k] + lam * (0.5 * (Y[p[0]] + Y[p[1]]) - Y[k]) if p else Y[k] for k, p in zip(ks, pairs)]
            for k, x, y in zip(ks, ux, uy):
                X[k] = x
                Y[k] = y
    # 4. A light micro-bevel on top (real cast edges are never razor sharp,
    #    and it mops up what is left of the steps).
    round_all(X, Y, ER_BEVEL)


def _reproject(B, D, OX, OY, PL):
    """after smoothing, put every cut vertex back exactly on the flat face it
    belongs to (or on the corner where two faces meet), inside its own section.
    The smoothing evens out where vertices sit; this keeps the faces truly flat
    and the corners truly straight, so no saw-tooth or striations remain."""
    if not DEZIGZAG:
        return
    bxl, byl, dxl, dyl = B["bx"], B["by"], B["dx"], B["dy"]
    for k, on in PL.items():
        if not on:
            continue
        x = bxl[k] + D[k] * dxl[k] + OX[k]
        y = byl[k] + D[k] * dyl[k] + OY[k]
        a1, b1, c1 = on[0]
        if len(on) >= 2:
            a2, b2, c2 = on[1]
            det = a1 * b2 - a2 * b1
            if abs(det) > 0.05:                  # a real corner: snap onto it
                nx_ = (-c1 * b2 + c2 * b1) / det
                ny_ = (-a1 * c2 + a2 * c1) / det
                if (nx_ - x) ** 2 + (ny_ - y) ** 2 < 0.25:
                    OX[k] += nx_ - x
                    OY[k] += ny_ - y
                    continue
        g = a1 * x + b1 * y + c1                 # one face: drop straight onto it
        OX[k] -= g * a1
        OY[k] -= g * b1


DEZIGZAG = True       # remove section-to-section saw-teeth on steep walls
DZ_PASSES = 3         # Taubin passes (each = one shrink + one inflate step)


def _dezigzag(B, fields, moved, passes=None):
    """Each cross-section is cut on its own, so a steep wall can get a vertex on
    its corner in one section and miss it in the next; side by side that reads
    as a comb of teeth. A Taubin low-pass along the ring (across sections only,
    never within a section) removes that 2-3 section alternation and leaves
    broader shapes and the crisp corners inside each section as they are.
    Only vertices the step actually moved (and their direct neighbours) change."""
    if not DEZIGZAG:
        return
    nt, M = B["nt"], B["M"]
    act = [False] * (nt * M)
    for k in range(nt * M):
        if moved[k]:
            i, j = k // M, k % M
            act[k] = True
            act[((i + 1) % nt) * M + j] = True
            act[((i - 1) % nt) * M + j] = True
    ks = [k for k in range(nt * M) if act[k]]
    if not ks:
        return
    NV = nt * M
    for F in fields:
        for _ in range(passes or DZ_PASSES):
            for lam in (0.5, -0.53):
                upd = []
                for k in ks:
                    i = k // M
                    j = k - i * M
                    a = F[((i - 1) % nt) * M + j]
                    b = F[((i + 1) % nt) * M + j]
                    upd.append(F[k] + lam * (0.5 * (a + b) - F[k]))
                for k, v in zip(ks, upd):
                    F[k] = v


# --------------------------------------------------------------------------
# cache keys
# --------------------------------------------------------------------------
BASE_KEYS = [p[1] for p in PARAMS if p[0] in ("RING", "SAFETY FLOOR", "FLOW")] + \
    ["form_intensity", "master_seed", "bottom_calm", "resolution"]
FORM_KEYS = [p[1] for p in PARAMS if p[0] in
             ("LUMPS", "STRANDS", "BOULDERS", "SHARDS", "TERRACE")]
CUT_KEYS = [p[1] for p in PARAMS if p[0] == "CUTS"]


def _key(P, names):
    return tuple(P[n] for n in names)


def _cached(cache, name, key, fn):
    hit = cache.get(name)
    if hit is not None and hit[0] == key:
        return hit[1]
    val = fn()
    cache[name] = (key, val)
    return val


def complete_params(raw):
    P = dict(DEFAULTS)
    for k, v in (raw or {}).items():
        if k in SPEC:
            dec = SPEC[k][5]
            if dec == -1:
                P[k] = bool(v)
            elif dec == 0:
                P[k] = int(round(float(v)))
            else:
                P[k] = float(v)
    return P


# --------------------------------------------------------------------------
# full pipeline
# --------------------------------------------------------------------------
def generate(raw_params=None, cache=None):
    P = complete_params(raw_params)
    if cache is None:
        cache = {}
    kb = _key(P, BASE_KEYS)
    B = _cached(cache, "base", kb, lambda: build_base(P))
    kf = kb + _key(P, FORM_KEYS)
    D = _cached(cache, "form", kf, lambda: build_organic(P, B))
    if CUT_MODE == "boolean":
        # the cuts are real 3D wedges subtracted later (cut_worker.py, manifold3d):
        # the grid stays uncut, only the plan travels
        OX = OY = [0.0] * B["NV"]
        cutters = _cached(cache, "cutplan", kf + _key(P, CUT_KEYS), lambda: cut_plan(P, B, D))
    else:
        OX, OY = _cached(cache, "cuts", kf + _key(P, CUT_KEYS), lambda: build_cuts(P, B, D))
        cutters = None

    nt, M, NV = B["nt"], B["M"], B["NV"]
    sec = B["sec"]
    Dfin = D

    R_in = B["R_in"]
    bx, by, nx = B["bx"], B["by"], B["nx"]
    ddx, ddy = B["dx"], B["dy"]
    verts = [None] * NV
    fx = [0.0] * NV
    fy = [0.0] * NV
    for k in range(NV):
        fx[k] = bx[k] + Dfin[k] * ddx[k] + OX[k]
        fy[k] = by[k] + Dfin[k] * ddy[k] + OY[k]
    _round_edges(P, B, fx, fy, OX, OY)
    for i in range(nt):
        S = sec[i]
        ct, st, zc = S["c"], S["s"], S["zc"]
        base = i * M
        for j in range(M):
            k = base + j
            r = R_in + fx[k]
            verts[k] = (r * ct, fy[k] + zc, r * st)
    faces = []
    for i in range(nt):
        i2 = (i + 1) % nt
        for j in range(M):
            j2 = (j + 1) % M
            faces.append((i * M + j, i * M + j2, i2 * M + j2, i2 * M + j))
    split = quad_splits(verts, faces)

    # ---- analysis: radial wall thickness per section
    thick = [None] * NV
    min_c = (1e9, 0.0)
    min_any = (1e9, 0.0)
    width_min, width_max, t_max = 1e9, 0.0, 0.0
    for i in range(nt):
        base = i * M
        inn = []
        ymin, ymax, xmax = 1e9, -1e9, 0.0
        for j in range(M):
            k = base + j
            if nx[k] < -0.6:
                inn.append((fy[k], fx[k]))
            ymin = min(ymin, fy[k])
            ymax = max(ymax, fy[k])
            xmax = max(xmax, fx[k])
        width_min = min(width_min, ymax - ymin)
        width_max = max(width_max, ymax - ymin)
        t_max = max(t_max, xmax)
        inn.sort()
        ys = [p[0] for p in inn]
        if len(ys) < 2:
            continue
        quarter = 0.25 * sec[i]["W"]
        deg = math.degrees(sec[i]["th"])
        for j in range(M):
            k = base + j
            if nx[k] <= 0.25:
                continue
            y = fy[k]
            if y <= ys[0] or y >= ys[-1]:
                continue
            q = bisect.bisect_left(ys, y)
            y0, x0 = inn[q - 1]
            y1, x1 = inn[q]
            xi = x0 + (x1 - x0) * ((y - y0) / (y1 - y0) if y1 > y0 else 0.0)
            t = fx[k] - xi
            thick[k] = t
            if t < min_any[0]:
                min_any = (t, deg)
            if abs(y) <= quarter and t < min_c[0]:
                min_c = (t, deg)

    vol = 0.0
    for (a, b, c, d) in faces:
        A, Bv, C, Dv = verts[a], verts[b], verts[c], verts[d]
        for (p, q, r) in ((A, Bv, C), (A, C, Dv)):
            vol += (p[0] * (q[1] * r[2] - q[2] * r[1]) - p[1] * (q[0] * r[2] - q[2] * r[0]) +
                    p[2] * (q[0] * r[1] - q[1] * r[0]))
    vol = abs(vol) / 6000.0     # mm3 -> cm3

    ID = 2.0 * R_in
    size = P["ring_size"] if P["inner_diameter"] <= 0 else (ID - 11.63) / 0.8128
    lines = [
        "ROCK RING  |  US %.2f  |  inner diameter %.2f mm  |  circumference %.2f mm" % (
            size, ID, math.pi * ID),
        "mesh: %d vertices, %d quads, closed" % (NV, len(faces)),
        "wall (radial, central half of band): min %.2f mm at %d deg   [floor %.2f bottom / %.2f elsewhere]" % (
            min_c[0], int(round(min_c[1])), P["min_wall_bottom"], P["min_wall"]),
        "wall (radial, anywhere over the bore incl. rounded edges): min %.2f mm at %d deg" % (
            min_any[0], int(round(min_any[1]))),
        "band width %.2f - %.2f mm   |   max wall %.2f mm" % (width_min, width_max, t_max),
        "volume %.3f cm3  ->  silver 925 ~ %.1f g  |  14k ~ %.1f g  |  18k ~ %.1f g" % (
            vol, vol * DENS_SILVER, vol * DENS_14K, vol * DENS_18K),
        "(angles: 90 = top, 270 = bottom; finger axis = world Y)",
    ]
    return dict(verts=verts, faces=faces, thick=thick, D=Dfin, report="\n".join(lines),
                width=(width_min, width_max), max_wall=t_max, inner_diameter=ID,
                min_wall=min_c[0], min_any=min_any[0], volume=vol, params=P, nt=nt, M=M,
                split=split, cutters=cutters, core=core_tube(P, B) if cutters else None)


# ---------------------------------------------------------------------------
# BOOLEAN CUTS: each chisel cut is a convex 3D wedge (an intersection of
# planes). cut_worker.py (manifold3d) subtracts them from the uncut ring, after
# removing the protected core from them, so faces are exactly flat, edges are
# exactly straight at any angle, a cut may run out through any side, and no cut
# can reach the core (wall thickness floors hold by construction).
# ---------------------------------------------------------------------------
CUT_MODE = "boolean"   # "boolean" (needs cut_worker.py + manifold3d) or "grid" (old slice-by-slice cuts)
CORE_MARGIN = 0.02     # mm of extra metal kept around the protected core


def cut_planes(P, C, open_sides=()):
    """the planes of one cut wedge, as (nx, ny, nz, o) with the wedge = {n.x <= o}.
    open_sides: walls moved out past the band edge (0 = +stroke end, 1 = -stroke end,
    2 = +side, 3 = -side), so the cut runs straight out through the edge there."""
    ta = math.tan(math.radians(lerp(60.0, 6.0, clamp(P["cut_stop"], 0.0, 1.0))))
    p0, n0, sd, u, O, nc = C["p0"], C["n0"], C["s"], C["u"], C["O"], C["nc"]
    L, W, tp = C["L"], C["W"], C["taper"]
    hw0 = 0.5 * W * (1.0 - 0.5 * tp)
    kk = W * tp / (2.0 * L)
    raw = [((-nc[0], -nc[1], -nc[2]), -v_dot(nc, O))]             # chisel face
    for (N, extra) in (((sd[0] - ta * n0[0], sd[1] - ta * n0[1], sd[2] - ta * n0[2]), 0.5 * L),
                       ((-sd[0] - ta * n0[0], -sd[1] - ta * n0[1], -sd[2] - ta * n0[2]), 0.5 * L),
                       ((u[0] - kk * sd[0] - ta * n0[0], u[1] - kk * sd[1] - ta * n0[1],
                         u[2] - kk * sd[2] - ta * n0[2]), hw0),
                       ((-u[0] - kk * sd[0] - ta * n0[0], -u[1] - kk * sd[1] - ta * n0[1],
                         -u[2] - kk * sd[2] - ta * n0[2]), hw0)):
        raw.append((N, v_dot(N, p0) + extra))
    out = []
    for q, (N, o) in enumerate(raw):
        l = math.sqrt(N[0] * N[0] + N[1] * N[1] + N[2] * N[2])
        if q > 0 and (q - 1) in open_sides:
            o += (FIN_MIN + 2.5) * l      # move that wall out past the edge of the band
        out.append([N[0] / l, N[1] / l, N[2] / l, o / l])
    # cap: a plane a little above the surface, so hulls of neighbouring cuts stay local
    cap = (n0[0], n0[1], n0[2], v_dot(n0, p0) + CUT_CAP)
    return dict(planes=out, cap=cap, center=tuple(p0), reach=float(C["L"] + C["W"] + 4.0 * C["depth"] + 4.0))


SHARD_EDGE_MM = 0.25     # narrowest shard border blend (mm): lower = crisper chips
CUT_FLOOR_MARGIN = 0.15  # mm of metal always left between a chisel floor and the core
CUT_CAP = 1.5          # mm above the cut point that a merged pair of cuts reaches
FIN_MIN = 1.0          # mm: a cut that stops closer than this to a band edge runs out through it
                       # instead, and two cuts closer than cut_merge are merged (no thin fins)


def _open_sides(P, B, D, C):
    """which walls of a cut leave a fin thinner than FIN_MIN against the edge of
    the band: beyond them the surface turns away (the side face) or ends"""
    nt, M = B["nt"], B["M"]
    p0, n0, sd, u = C["p0"], C["n0"], C["s"], C["u"]
    tp = C["taper"]
    ext = (0.5 * C["L"], 0.5 * C["L"], 0.5 * C["W"] * (1.0 - 0.5 * tp), 0.5 * C["W"] * (1.0 - 0.5 * tp))
    dirs = (sd, (-sd[0], -sd[1], -sd[2]), u, (-u[0], -u[1], -u[2]))
    i0 = C["k0"] // M
    fin = FIN_MIN * P.get("_kf", 1.0)
    w = min(nt // 2 - 1, int((max(ext) + fin + 1.0) / (B["R_in"] * B["dth"])) + 2)
    cand = []
    for di in range(-w, w + 1):
        base = ((i0 + di) % nt) * M
        for j in range(M):
            k = base + j
            cand.append((k, _p3(B, D, k)))
    opened = []
    for q in range(4):
        h, e = dirs[q], ext[q]
        for t in (0.25, 0.5, 0.75, 1.0):
            qx, qy, qz = (p0[0] + (e + t * fin) * h[0], p0[1] + (e + t * fin) * h[1], p0[2] + (e + t * fin) * h[2])
            best, bk = 1e18, -1
            for k, pp in cand:
                d2 = (pp[0] - qx) ** 2 + (pp[1] - qy) ** 2 + (pp[2] - qz) ** 2
                if d2 < best:
                    best, bk = d2, k
            if best > 1.0 or v_dot(_n3(B, bk), n0) < 0.35:          # fell off / round the edge
                opened.append(q)
                break
    return tuple(opened)


def _cut_pairs(specs, merge):
    """pairs of cuts that almost touch (they would leave a thin fin between them)"""
    pairs = []
    n = len(specs)
    for a in range(n):
        for b in range(a + 1, n):
            A, Bc = specs[a], specs[b]
            nn = v_norm((A["n0"][0] + Bc["n0"][0], A["n0"][1] + Bc["n0"][1], A["n0"][2] + Bc["n0"][2]))
            d = (Bc["p0"][0] - A["p0"][0], Bc["p0"][1] - A["p0"][1], Bc["p0"][2] - A["p0"][2])
            dn = v_dot(d, nn)
            dt = (d[0] - dn * nn[0], d[1] - dn * nn[1], d[2] - dn * nn[2])
            dist = math.sqrt(v_dot(dt, dt))
            if dist < 1e-6:
                continue
            dirv = (dt[0] / dist, dt[1] / dist, dt[2] / dist)

            def ext(C):
                return abs(v_dot(dirv, C["s"])) * 0.5 * C["L"] + abs(v_dot(dirv, C["u"])) * 0.5 * C["W"]
            gap = dist - ext(A) - ext(Bc)
            if -0.6 * min(ext(A), ext(Bc)) <= gap < merge:
                pairs.append((a, b))
    return pairs


def cut_plan(P, B, D):
    """the same cuts the grid version makes, as wedges"""
    I = P["form_intensity"]
    nc = int(round(P["cut_count"]))
    if nc <= 0 or P["cut_depth"] <= 0 or I <= 0:
        return None                   # no cuts: the plain grid ring is final
    rng = Rng(P["cut_seed"] + 1000 * P["master_seed"] + 7)
    smp = _weights(B, P["cut_top_bias"], outward=1.0)
    Z = [0.0] * B["NV"]
    specs = [_cut_spec(P, B, D, Z, Z, rng, smp) for _ in range(nc)]
    # cuts that almost touch get a bridge cut between them (no thin fin left)
    specs += _cut_bridges(specs, P["cut_merge"])
    wedges = [cut_planes(P, C, _open_sides(P, B, D, C)) for C in specs]
    # keep every chisel floor above the protected core: a cut that would reach
    # it gets shallower, so the smooth core surface never shows inside a cut
    core = core_tube(P, B)["verts"]
    for w in wedges:
        nx, ny, nz, o = w["planes"][0]               # floor: cut = {-nc.x <= -nc.O}
        walls = w["planes"][1:]
        need = -o
        cx, cy, cz = w["center"]
        rr = w["reach"] ** 2
        for (x, y, z) in core:
            if (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2 > rr:
                continue
            ok = True
            for (ax, ay, az, ao) in walls:
                if ax * x + ay * y + az * z > ao:
                    ok = False
                    break
            if ok:
                v = -(nx * x + ny * y + nz * z) + CUT_FLOOR_MARGIN   # nc.x + margin
                if v > need:
                    need = v
        w["planes"][0] = (nx, ny, nz, -need)
    return dict(wedges=wedges, hulls=[])


def core_tube(P, B, mc=24):
    """the protected core (rounded box in every section, grown by CORE_MARGIN)
    as an nt x mc grid of 3D points, closed around the ring"""
    R_in, pts = B["R_in"], []
    per_corner = mc // 4
    for S in B["sec"]:
        cx, hx, hy = S["cx"], S["hx"] + CORE_MARGIN, S["hy"] + CORE_MARGIN
        rr = S["rr"] + CORE_MARGIN
        for q, (sx, sy, a0) in enumerate(((1, 1, 0.0), (-1, 1, 0.5 * math.pi), (-1, -1, math.pi), (1, -1, 1.5 * math.pi))):
            ccx, ccy = cx + sx * (hx - rr), sy * (hy - rr)
            for t in range(per_corner):
                a = a0 + 0.5 * math.pi * t / (per_corner - 1)
                x, y = ccx + rr * math.cos(a), ccy + rr * math.sin(a)
                r = R_in + x
                pts.append((r * S["c"], y + S["zc"], r * S["s"]))
    return dict(nt=B["nt"], mc=4 * per_corner, verts=pts)


SPLIT_MARGIN = 0.02   # only leave the default diagonal when the fold is clearly on the other one


def quad_splits(verts, faces):
    """For each quad (a, b, c, d): 0 = split along a-c, 1 = split along b-d.
    A crisp edge that runs diagonally across the grid lands on quad diagonals;
    folding each quad along the diagonal that matches the surface keeps the
    edge straight instead of a saw-tooth. Vertex positions are not touched."""
    out = [0] * len(faces)
    for f, (a, b, c, d) in enumerate(faces):
        A, Bv, C, Dv = verts[a], verts[b], verts[c], verts[d]
        abx, aby, abz = Bv[0] - A[0], Bv[1] - A[1], Bv[2] - A[2]
        acx, acy, acz = C[0] - A[0], C[1] - A[1], C[2] - A[2]
        adx, ady, adz = Dv[0] - A[0], Dv[1] - A[1], Dv[2] - A[2]
        # split a-c: triangles (a, b, c) and (a, c, d)
        n1 = (aby * acz - abz * acy, abz * acx - abx * acz, abx * acy - aby * acx)
        n2 = (acy * adz - acz * ady, acz * adx - acx * adz, acx * ady - acy * adx)
        # split b-d: triangles (a, b, d) and (b, c, d)
        n3 = (aby * adz - abz * ady, abz * adx - abx * adz, abx * ady - aby * adx)
        bcx, bcy, bcz = C[0] - Bv[0], C[1] - Bv[1], C[2] - Bv[2]
        bdx, bdy, bdz = Dv[0] - Bv[0], Dv[1] - Bv[1], Dv[2] - Bv[2]
        n4 = (bcy * bdz - bcz * bdy, bcz * bdx - bcx * bdz, bcx * bdy - bcy * bdx)
        l1 = math.sqrt(n1[0] ** 2 + n1[1] ** 2 + n1[2] ** 2) * math.sqrt(n2[0] ** 2 + n2[1] ** 2 + n2[2] ** 2)
        l2 = math.sqrt(n3[0] ** 2 + n3[1] ** 2 + n3[2] ** 2) * math.sqrt(n4[0] ** 2 + n4[1] ** 2 + n4[2] ** 2)
        if l1 < 1e-18 or l2 < 1e-18:
            continue
        c_ac = (n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2]) / l1
        c_bd = (n3[0] * n4[0] + n3[1] * n4[1] + n3[2] * n4[2]) / l2
        if c_bd > c_ac + SPLIT_MARGIN:
            out[f] = 1
    return out




# ==========================================================================
# WEBSITE LAYER  -  five 0-100 controls -> engine parameters
# ==========================================================================
VERSION = "website_ring 1.6"

# studio look: fixed for every customer (cuts from the studio file)
FIXED = {
    "flow_waves": 3,
    # reference look: slim rocky band, heavy top, light sides and bottom
    "top_focus": 1.3, "lump_ridge": 0.45,
    "strand_amp": 0.4,
    "side_relief": 0.45,      # rock relief at the sides = 45 % of the top
    "bottom_calm": 0.7,       # bottom 70 % calmer than the sides
    "lump_center": 0.4,       # lumps carve almost as much as they add
    # safety floors (never scaled with ring size)
    "min_wall": 1.9, "min_wall_bottom": 1.8, "min_width": 1.8,
    "cut_depth": 0.63,
    "cut_angle": 72, "cut_angle_var": 72, "cut_wedge": 0.75, "cut_taper": 0.79,
    "cut_tilt": 15, "cut_stop": 0.23, "cut_top_bias": 0.3,
}
RING_SIZE = dict(name="ring_size", label="Size (US)", default=8.5, min=3.0, max=16.0, step=0.25)
REF_ID = 11.63 + 0.8128 * 8.5          # 18.54 mm: the size everything was tuned at

CONTROLS = ("form", "cuts", "flow", "mass", "shards")
QUALITY_RES = {0: 0.32, 1: 0.20, 2: 0.08}   # 2 = STL export for printing


def _num(v, default, lo, hi):
    """robust input: None / text / NaN -> default, then clamp"""
    try:
        f = float(v)
        if f != f:                      # NaN
            f = default
    except (TypeError, ValueError):
        f = default
    return clamp(f, lo, hi)


SEEDS = ("form_seed", "cuts_seed", "flow_seed", "mass_seed", "shards_seed")
SEED_MAX = 99999
MASS_UI_TO_ENGINE = 0.60  # UI 0-100 maps to the original engine range 0-60
MASS_SQUARE_SPAN = 10.0    # engine mass 50 -> 60 squares off the top fully


def map_controls(form=50, cuts=50, flow=50, mass=50, shards=50,
                 ring_size=8.5, quality=0, form_seed=0, cuts_seed=0,
                 flow_seed=0, mass_seed=0, shards_seed=0):
    """customer controls -> (engine params, controls actually used)"""
    c = {
        "form": _num(form, 50, 0, 100),
        "cuts": _num(cuts, 50, 0, 100),
        "flow": _num(flow, 50, 0, 100),
        "mass": _num(mass, 50, 0, 100),
        "shards": _num(shards, 50, 0, 100),
        "ring_size": round(_num(ring_size, 8.5, 3, 16), 2),
        "quality": int(round(_num(quality, 0, 0, 2))),
    }
    for name, v in zip(SEEDS, (form_seed, cuts_seed, flow_seed, mass_seed, shards_seed)):
        c[name] = int(round(_num(v, 0, 0, SEED_MAX)))
    t = dict((k, c[k] / 100.0) for k in CONTROLS)
    # engine mass has two halves: 0-50 slim -> heavy; 50-60 squares off the
    # top while the sides and lumps thin a little; above 60 it holds.
    mass_engine = c["mass"] * MASS_UI_TO_ENGINE
    m1 = min(mass_engine, 50.0) / 50.0
    m2 = min(max(mass_engine - 50.0, 0.0), MASS_SQUARE_SPAN) / MASS_SQUARE_SPAN
    P = dict(FIXED)
    P["ring_size"] = c["ring_size"]
    P["master_seed"] = 0
    P["resolution"] = QUALITY_RES[c["quality"]]
    # seeds: every seed 0 = the studio look. Each "regenerate" (+1) re-rolls
    # only its own layer.
    #   form + mass -> the organic masses (lumps and strands live in both,
    #                  so the two seeds are combined)
    #   cuts        -> chisel cut placement and shapes
    #   flow        -> sway / lean / edge wobble / swelling pattern
    #   shards      -> Voronoi chip pattern
    P["lump_seed"] = 3 + 1009 * c["form_seed"] + 7919 * c["mass_seed"]
    P["cut_seed"] = 531 + c["cuts_seed"]
    P["flow_seed"] = 1 + c["flow_seed"]
    P["shard_seed"] = 9 + c["shards_seed"]
    # ---------------------------------------------------------------
    # THICKNESS: three-point profile bottom / sides / top. Mass goes mostly
    # to the top; sides and bottom stay light (see the module notes).
    # RING SIZE: walls and widths scale with 60 % of the inner-diameter
    # change, rock features (lumps, cuts, chips, sway) scale fully, the
    # safety floors never scale.
    # ---------------------------------------------------------------
    k = (11.63 + 0.8128 * c["ring_size"]) / REF_ID
    kt = 1.0 + 0.6 * (k - 1.0)
    kf = k
    # 1 form (combined budget: eases ~15 % when flow and mass are both high)
    P["form_intensity"] = (0.65 + 0.7 * t["form"]) * (1.0 - 0.15 * t["flow"] * m1)
    # 2 cuts: count, with the fin-merging distance growing with it
    n = int(round(5 + 15 * t["cuts"]))
    P["cut_count"] = n
    P["cut_merge"] = (1.0 + 1.5 * (n - 5) / 15.0) * kf
    P["cut_length"] = 7.0 * kf
    P["cut_width"] = 2.68 * kf
    # 3 flow: sway, with the lean and edge wobble moving along
    P["sway"] = (0.15 + 0.75 * t["flow"]) * kf
    P["roll"] = 4 + 10 * t["flow"]
    P["edge_wobble"] = (0.15 + 0.2 * t["flow"]) * kf
    # 4 mass: mostly the TOP gets heavier
    P["wall_bottom"] = max(2.0, 2.0 * kt)
    P["wall_side"] = max(2.1, (2.2 + 0.2 * m1 - 0.15 * m2) * kt)
    P["wall_top"] = (2.9 + 0.8 * m1) * kt
    P["width_bottom"] = 3.0 * kt
    P["top_square"] = m2
    P["width_side"] = (3.4 + 0.3 * m1 - 0.2 * m2) * kt
    P["width_top"] = (4.2 + 1.0 * m1) * kt
    P["edge_ramp"] = 1.0 * kt
    P["lump_amp"] = (0.6 + 0.4 * m1 - 0.15 * m2) * kf
    P["lump_scale"] = 6.0 * kf
    P["swell"] = 0.12 + 0.1 * m1 - 0.04 * m2
    # 5 shards: one intensity for depth, coverage, cell size and crispness
    P["shard_depth"] = 0.15 + 0.45 * t["shards"]
    P["shard_coverage"] = 0.35 + 0.35 * t["shards"]
    P["shard_size"] = (3.0 - 1.0 * t["shards"]) * kf
    P["shard_blend"] = 0.12 - 0.08 * t["shards"]
    return P, c


def build_ring(form=50, cuts=50, flow=50, mass=50, shards=50,
               ring_size=8.5, quality=0, form_seed=0, cuts_seed=0,
               flow_seed=0, mass_seed=0, shards_seed=0, cache=None):
    """returns (engine output dict or None, info dict)"""
    import time
    t0 = time.time()
    P, used = map_controls(form, cuts, flow, mass, shards, ring_size, quality,
                           form_seed, cuts_seed, flow_seed, mass_seed, shards_seed)
    try:
        out = generate(P, cache)
    except Exception as e:      # never crash the endpoint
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
        "min_wall_floor_mm": out["params"]["min_wall"],
        "band_width_mm": [round(out["width"][0], 2), round(out["width"][1], 2)],
        "max_wall_mm": round(out["max_wall"], 2),
        "volume_cm3": round(vol, 4),
        "weight_g": {"silver925": round(vol * DENS_SILVER, 2),
                     "gold14k": round(vol * DENS_14K, 2),
                     "gold18k": round(vol * DENS_18K, 2)},
        "vertices": len(out["verts"]), "faces": len(out["faces"]),
        "controls": used,
        "resolved": dict((k, round(v, 4) if isinstance(v, float) else v)
                         for k, v in sorted(out["params"].items())),
    }
    return out, info


class _LRU(object):
    """tiny result cache shared by requests in one Compute worker"""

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


def write_stl(out, path):
    """binary STL (mm) - for testing outside Rhino"""
    import struct
    V = out["verts"]
    tris = []
    sp = out.get("split") or [0] * len(out["faces"])
    for (a, b, c, d), s in zip(out["faces"], sp):
        if s:
            tris.append((a, b, d))
            tris.append((b, c, d))
        else:
            tris.append((a, b, c))
            tris.append((a, c, d))
    with open(path, "wb") as f:
        f.write(b"website_ring".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        for (a, b, c) in tris:
            p, q, r = V[a], V[b], V[c]
            n = v_norm(v_cross((q[0] - p[0], q[1] - p[1], q[2] - p[2]),
                               (r[0] - p[0], r[1] - p[1], r[2] - p[2])))
            f.write(struct.pack("<12fH", n[0], n[1], n[2], p[0], p[1], p[2],
                                q[0], q[1], q[2], r[0], r[1], r[2], 0))


# ==========================================================================
# GRASSHOPPER / RHINO COMPUTE GLUE
# ==========================================================================
try:
    ghenv  # noqa: F821
    IN_GH = True
except NameError:
    IN_GH = False


def _gh_input(name, default):
    v = globals().get(name, None)
    return default if v is None else v


def _gh_main():
    import json
    import Rhino.Geometry as rg
    try:
        import scriptcontext as sc
        store = sc.sticky
    except Exception:
        store = {}
    lru = store.get("website_ring_lru")
    if lru is None:
        lru = _LRU(8)
        store["website_ring_lru"] = lru
    stage_cache = store.get("website_ring_stages")
    if stage_cache is None:
        stage_cache = {}
        store["website_ring_stages"] = stage_cache

    args = dict(form=_gh_input("form", 50), cuts=_gh_input("cuts", 50),
                flow=_gh_input("flow", 50), mass=_gh_input("mass", 50),
                shards=_gh_input("shards", 50), ring_size=_gh_input("ring_size", 8.5),
                quality=_gh_input("quality", 0),
                form_seed=_gh_input("form_seed", 0), cuts_seed=_gh_input("cuts_seed", 0),
                flow_seed=_gh_input("flow_seed", 0), mass_seed=_gh_input("mass_seed", 0),
                shards_seed=_gh_input("shards_seed", 0))
    _P, used = map_controls(**args)
    key = tuple(sorted(used.items()))
    hit = lru.get(key)
    if hit is not None:
        mesh, info = hit
        info = dict(info, cached=True)
        return mesh, json.dumps(info)

    out, info = build_ring(cache=stage_cache, **args)
    if out is None:
        try:
            ghenv.Component.Message = "error"  # noqa: F821
        except Exception:
            pass
        return None, json.dumps(info)
    mesh = rg.Mesh()
    for (x, y, z) in out["verts"]:
        mesh.Vertices.Add(x, y, z)
    for (a, b, c, d) in out["faces"]:
        mesh.Faces.AddFace(a, b, c, d)
    mesh.Normals.ComputeNormals()
    mesh.Compact()
    try:
        if mesh.SolidOrientation() < 0:
            mesh.Flip(True, True, True)
    except Exception:
        pass
    info["cached"] = False
    lru.put(key, (mesh, info))
    try:
        ghenv.Component.Message = "US %.2f | %.1f g Ag | %d ms" % (  # noqa: F821
            info["ring_size"], info["weight_g"]["silver925"], info["ms"])
    except Exception:
        pass
    return mesh, json.dumps(info)


ring = None
info = None
if IN_GH:
    ring, info = _gh_main()


# ==========================================================================
# command line (testing without Rhino)
# ==========================================================================
if __name__ == "__main__" and not IN_GH:
    import sys
    import json
    kw = {}
    stl = None
    argv = sys.argv[1:]
    q = 0
    while q < len(argv):
        a_ = argv[q]
        if a_ == "--stl" and q + 1 < len(argv):
            stl = argv[q + 1]
            q += 2
            continue
        if "=" in a_:
            k_, v_ = a_.split("=", 1)
            kw[k_] = float(v_)
        q += 1
    out_, info_ = build_ring(**kw)
    print(json.dumps(dict((k_, v_) for k_, v_ in info_.items() if k_ != "resolved"), indent=1))
    if stl and out_ is not None:
        write_stl(out_, stl)
        print("wrote " + stl)
