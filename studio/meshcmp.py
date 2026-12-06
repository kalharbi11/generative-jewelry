#!/usr/bin/env python3
"""
Compare two binary STL files and print compact JSON: counts, bounding boxes,
volume, area, surface distance (both directions) and watertightness.

  python studio/meshcmp.py before.stl after.stl [--tol 0.02] [--samples 20000]

Surface distance: N area-weighted points are sampled on each surface (fixed
RNG seed). For each, the nearest points of a reference cloud on the other surface (all
triangle centroids plus dense area samples) are found (scipy cKDTree when scipy imports, else a numpy grid hash; the "kdtree"
key says which), then the exact distance to the triangles of the 6 nearest is taken. So
the distance is an upper bound on the true point-to-surface distance, tight to
well under 0.01 mm, and a re-triangulated copy of the same surface reads ~0. Verdict is "same form" when p95 < tol (mm) and volume differs < 0.5%.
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


def sample(tris, n, seed=1, with_index=False):
    """n area-weighted random points on the surface (and the triangle of each, with_index=True)"""
    rng = np.random.default_rng(seed)
    ar = areas(tris)
    idx = rng.choice(len(tris), size=n, p=ar / ar.sum())
    u, v = rng.random(n), rng.random(n)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    t = tris[idx]
    pts = t[:, 0] + u[:, None] * (t[:, 1] - t[:, 0]) + v[:, None] * (t[:, 2] - t[:, 0])
    return (pts, idx) if with_index else pts


def point_triangle_dist(p, a, b, c):
    """exact distance from points p (n,3) to triangles a,b,c (n,3 each), Ericson's closest-point regions"""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = p - b
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = p - c
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    with np.errstate(divide="ignore", invalid="ignore"):
        den = va + vb + vc
        v, w = vb / den, vc / den                                        # inside the face
        q = a + ab * v[:, None] + ac * w[:, None]
        e = [((d1 <= 0) & (d2 <= 0), a),                                 # vertex regions
             ((d3 >= 0) & (d4 <= d3), b),
             ((d6 >= 0) & (d5 <= d6), c)]
        t = d1 / (d1 - d3)                                               # edge ab
        e.append(((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + ab * t[:, None]))
        t = d2 / (d2 - d6)                                               # edge ac
        e.append(((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + ac * t[:, None]))
        t = (d4 - d3) / ((d4 - d3) + (d5 - d6))                          # edge bc
        e.append(((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0), b + (c - b) * t[:, None]))
    done = np.zeros(len(p), bool)
    for m, r in e:                    # first matching region wins, as in the scalar algorithm
        m = m & ~done
        q[m] = r[m]
        done |= m
    d = np.linalg.norm(p - q, axis=1)
    return np.where(np.isfinite(d), d, np.linalg.norm(ap, axis=1))     # degenerate triangle: distance to a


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

    def query(self, q, k=1):
        """-> (distances, indices) of the k nearest points, each (n, k), nearest first"""
        best = np.full((len(q), k), np.inf)
        arg = np.zeros((len(q), k), np.int64)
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
                t, key = todo[ok], self.key(c[ok])
                lo = np.searchsorted(self.sorted_key, key, "left")
                hi = np.searchsorted(self.sorted_key, key, "right")
                for i in np.flatnonzero(hi > lo):
                    ids = self.order[lo[i]:hi[i]]
                    dd = np.sqrt(((self.pts[ids] - q[t[i]]) ** 2).sum(axis=1))
                    if dd.min() >= best[t[i], -1]:
                        continue
                    allid = np.concatenate([arg[t[i]], ids])
                    alld = np.concatenate([best[t[i]], dd])
                    sel = np.argsort(alld, kind="stable")[:k]
                    best[t[i]], arg[t[i]] = alld[sel], allid[sel]
            # the k nearest are final once the searched shell reaches the k-th distance
            todo = todo[best[todo, -1] > r * self.cell]
        return best, arg


def nearest(ref, q, k=1):
    """-> (distances, indices into ref), each (n, k): the k nearest ref points for each q"""
    if cKDTree is not None:
        d, i = cKDTree(ref).query(q, k=k)
        return d.reshape(len(q), k), i.reshape(len(q), k)
    return GridHash(ref).query(q, k)


K_TRIS = 6     # triangles tried per point: those of its 6 nearest reference points


def reference(tris, dense):
    """points that locate the nearest triangle: every centroid (small triangles) plus dense area samples
    (large triangles), each with the index of its triangle"""
    pts, idx = sample(tris, dense, 2, True)
    return np.vstack([tris.mean(axis=1), pts]), np.concatenate([np.arange(len(tris)), idx])


def surface_dist(q, tris, ref, ref_tri):
    """q points -> upper bound of their distance to the surface `tris` (see the module docstring)"""
    d, i = nearest(ref, q, K_TRIS)
    best = d[:, 0]
    for j in range(i.shape[1]):
        t = tris[ref_tri[i[:, j]]]
        best = np.minimum(best, point_triangle_dist(q, t[:, 0], t[:, 1], t[:, 2]))
    return best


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
    da, _ = describe(ta)
    db, _ = describe(tb)
    sa, sb = sample(ta, samples), sample(tb, samples)
    dense = max(samples * 5, 100000)       # reference cloud: finds the right triangle, then exact distance
    ref_a, ia = reference(ta, dense)
    ref_b, ib = reference(tb, dense)
    sa_area = da["area_mm2"]
    ab, ba = surface_dist(sa, tb, ref_b, ib), surface_dist(sb, ta, ref_a, ia)
    vol = pct(da.pop("_vol"), db.pop("_vol"))
    area = pct(da.pop("_area"), db.pop("_area"))
    p95 = max(float(np.percentile(ab, 95)), float(np.percentile(ba, 95)))
    same = p95 < tol and abs(vol) < 0.5
    return {"a": da, "b": db, "volume_diff_pct": vol, "area_diff_pct": area,
            "dist_a_to_b_mm": dist_stats(ab), "dist_b_to_a_mm": dist_stats(ba),
            "samples": samples, "ref_spacing_mm": round(float(np.sqrt(sa_area / dense)), 4), "kdtree": "scipy" if cKDTree is not None else "numpy-grid", "tol_mm": tol,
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
