#!/usr/bin/env python3
"""
Compare two binary STL files and print compact JSON: counts, bounding boxes,
volume, area, surface distance (both directions) and watertightness.

  python studio/meshcmp.py before.stl after.stl [--tol 0.02] [--samples 20000]

Surface distance: N area-weighted points are sampled on each surface (fixed
RNG seed) and measured to the other surface's nearest sample or vertex, with a
scipy cKDTree when scipy imports, else a numpy grid hash ("kdtree" key says
which). Verdict is "same form" when p95 < tol (mm) and volume differs < 0.5%.
Watertight check welds vertices by rounding to 1e-5 mm, then counts boundary
edges (used once) and non-manifold edges (used more than twice).
"""
import argparse
import json
import sys

import numpy as np

try:
    from scipy.spatial import cKDTree
except Exception:
    cKDTree = None

WELD = 1e-5


def load_stl(path):
    """binary STL -> (n,3,3) float64 triangles"""
    with open(path, "rb") as f:
        raw = f.read()
    n = int.from_bytes(raw[80:84], "little")
    if len(raw) != 84 + 50 * n:
        sys.exit("%s: not a binary STL (size %d, header says %d triangles)" % (path, len(raw), n))
    rec = np.frombuffer(raw, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n, offset=84)
    return rec["v"].astype(np.float64)


def weld(tris):
    """-> (vertices (m,3), faces (n,3) int)"""
    q = np.round(tris.reshape(-1, 3) / WELD).astype(np.int64)
    uniq, inv = np.unique(q, axis=0, return_inverse=True)
    return uniq * WELD, inv.reshape(-1, 3)


def edge_counts(faces):
    e = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]
    _, cnt = np.unique(e, axis=0, return_counts=True)
    return int((cnt == 1).sum()), int((cnt > 2).sum())


def volume(tris):
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def areas(tris):
    return 0.5 * np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)


def sample(tris, n, seed=1):
    """n area-weighted random points on the surface"""
    rng = np.random.default_rng(seed)
    ar = areas(tris)
    idx = rng.choice(len(tris), size=n, p=ar / ar.sum())
    u, v = rng.random(n), rng.random(n)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    t = tris[idx]
    return t[:, 0] + u[:, None] * (t[:, 1] - t[:, 0]) + v[:, None] * (t[:, 2] - t[:, 0])


class GridHash:
    """numpy nearest-point search: cubic cells, expanding shell search"""

    def __init__(self, pts):
        self.pts = pts
        self.cell = max(float(np.cbrt(np.prod(np.maximum(np.ptp(pts, axis=0), 1e-6)) / len(pts))) * 2, 1e-6)
        self.lo = pts.min(axis=0)
        cells = np.floor((pts - self.lo) / self.cell).astype(np.int64)
        self.dim = cells.max(axis=0) + 3
        key = self.key(cells)
        order = np.argsort(key, kind="stable")
        self.sorted_key = key[order]
        self.order = order

    def key(self, c):
        return (c[..., 0] + 1) * self.dim[1] * self.dim[2] + (c[..., 1] + 1) * self.dim[2] + (c[..., 2] + 1)

    def query(self, q):
        best = np.full(len(q), np.inf)
        base = np.floor((q - self.lo) / self.cell).astype(np.int64)
        base = np.clip(base, -1, self.dim - 3)
        todo = np.arange(len(q))
        for r in range(0, 64):
            if not len(todo):
                break
            rng = np.arange(-r, r + 1)
            off = np.array([(x, y, z) for x in rng for y in rng for z in rng if max(abs(x), abs(y), abs(z)) == r])
            for o in off:
                c = base[todo] + o
                ok = np.all((c >= -1) & (c <= self.dim - 3), axis=1)
                if not ok.any():
                    continue
                t, k = todo[ok], self.key(c[ok])
                lo = np.searchsorted(self.sorted_key, k, "left")
                hi = np.searchsorted(self.sorted_key, k, "right")
                for i in np.flatnonzero(hi > lo):
                    p = self.pts[self.order[lo[i]:hi[i]]]
                    best[t[i]] = min(best[t[i]], np.sqrt(((p - q[t[i]]) ** 2).sum(axis=1).min()))
            # a point at distance d is safe once the searched shell reaches d
            todo = todo[best[todo] > r * self.cell]
        return best


def nearest(ref, q):
    if cKDTree is not None:
        return cKDTree(ref).query(q)[0]
    return GridHash(ref).query(q)


def dist_stats(d):
    return {"mean": round(float(d.mean()), 5), "p95": round(float(np.percentile(d, 95)), 5), "max": round(float(d.max()), 5)}


def describe(tris):
    v, f = weld(tris)
    bnd, nm = edge_counts(f)
    lo, hi = tris.reshape(-1, 3).min(axis=0), tris.reshape(-1, 3).max(axis=0)
    return {"triangles": len(tris), "vertices": len(v), "_vol": volume(tris), "_area": float(areas(tris).sum()),
            "bbox_min": [round(float(x), 4) for x in lo], "bbox_max": [round(float(x), 4) for x in hi],
            "volume_mm3": round(volume(tris), 3), "area_mm2": round(float(areas(tris).sum()), 3),
            "boundary_edges": bnd, "nonmanifold_edges": nm}, v


def pct(a, b):
    return round(100.0 * (b - a) / a, 4) if a else 0.0


def compare(path_a, path_b, tol=0.02, samples=20000):
    ta, tb = load_stl(path_a), load_stl(path_b)
    da, va = describe(ta)
    db, vb = describe(tb)
    sa, sb = sample(ta, samples), sample(tb, samples)
    dense = max(samples * 5, 100000)       # a denser reference keeps point-to-point error well under tol
    ref_a, ref_b = np.vstack([sa, sample(ta, dense, 2), va]), np.vstack([sb, sample(tb, dense, 2), vb])
    sa_area = da["area_mm2"]
    ab, ba = nearest(ref_b, sa), nearest(ref_a, sb)
    vol = pct(da.pop("_vol"), db.pop("_vol"))
    area = pct(da.pop("_area"), db.pop("_area"))
    p95 = max(float(np.percentile(ab, 95)), float(np.percentile(ba, 95)))
    same = p95 < tol and abs(vol) < 0.5
    return {"a": da, "b": db, "volume_diff_pct": vol, "area_diff_pct": area,
            "dist_a_to_b_mm": dist_stats(ab), "dist_b_to_a_mm": dist_stats(ba),
            "samples": samples, "resolution_mm": round(float(np.sqrt(sa_area / dense)), 4), "kdtree": "scipy" if cKDTree is not None else "numpy-grid", "tol_mm": tol,
            "verdict": "same form" if same else "different"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--tol", type=float, default=0.02, help="p95 distance tolerance in mm (default 0.02)")
    ap.add_argument("--samples", type=int, default=20000, help="surface samples per mesh (default 20000)")
    a = ap.parse_args()
    print(json.dumps(compare(a.a, a.b, a.tol, a.samples), separators=(",", ":")))


if __name__ == "__main__":
    main()
