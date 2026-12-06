import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import meshcmp  # noqa: E402

CORNERS = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
# 12 outward-facing triangles, indices into CORNERS (index = 4x+2y+z)
FACES = [(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4),
         (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)]


def cube(scale=1.0, drop=0):
    tris = np.array([CORNERS[list(f[::-1])] for f in FACES]) * scale
    return tris[drop:]


def write_stl(tris, path):
    rec = np.zeros(len(tris), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["v"] = tris
    with open(path, "wb") as f:
        f.write(b"\0" * 80 + len(tris).to_bytes(4, "little") + rec.tobytes())


class MeshCmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def path(self, name, tris):
        p = os.path.join(self.dir.name, name)
        write_stl(tris, p)
        return p

    def test_volume_and_same(self):
        a = self.path("a.stl", cube())
        r = meshcmp.compare(a, a, samples=500)
        self.assertAlmostEqual(r["a"]["volume_mm3"], 1.0, places=6)
        self.assertEqual(r["a"]["boundary_edges"], 0)
        self.assertEqual(r["verdict"], "same form")

    def test_scaled_is_different(self):
        r = meshcmp.compare(self.path("a.stl", cube()), self.path("b.stl", cube(1.02)), samples=500)
        self.assertAlmostEqual(r["volume_diff_pct"], 6.1208, places=3)
        self.assertEqual(r["verdict"], "different")
        self.assertGreater(r["dist_a_to_b_mm"]["max"], 0.005)

    def test_open_cube_boundary(self):
        r = meshcmp.compare(self.path("a.stl", cube()), self.path("b.stl", cube(drop=1)), samples=500)
        self.assertEqual(r["b"]["boundary_edges"], 3)
        self.assertEqual(r["b"]["nonmanifold_edges"], 0)
        self.assertEqual(r["b"]["triangles"], 11)

    def test_grid_hash_matches_brute_force(self):
        rng = np.random.default_rng(0)
        ref, q = rng.random((2000, 3)) * 5, rng.random((200, 3)) * 6 - 0.5
        brute = np.array([np.sqrt(((ref - p) ** 2).sum(1).min()) for p in q])
        d, i = meshcmp.GridHash(ref).query(q, 3)
        np.testing.assert_allclose(d[:, 0], brute, atol=1e-9)
        np.testing.assert_allclose(np.linalg.norm(ref[i[:, 0]] - q, axis=1), brute, atol=1e-9)
        third = np.array([np.sort(np.sqrt(((ref - p) ** 2).sum(1)))[2] for p in q])
        np.testing.assert_allclose(d[:, 2], third, atol=1e-9)

    def test_point_triangle_matches_dense_sampling(self):
        rng = np.random.default_rng(3)
        a, b, c = rng.random((3, 3))
        q = rng.random((300, 3)) * 3 - 1
        uv = rng.random((200000, 2))
        uv[uv.sum(1) > 1] = 1 - uv[uv.sum(1) > 1]
        pts = a + uv[:, :1] * (b - a) + uv[:, 1:] * (c - a)
        brute = np.array([np.sqrt(((pts - p) ** 2).sum(1).min()) for p in q])
        exact = meshcmp.point_triangle_dist(q, *(np.repeat(x[None], len(q), 0) for x in (a, b, c)))
        self.assertTrue(np.all(exact <= brute + 1e-12))
        np.testing.assert_allclose(exact, brute, atol=5e-3)

    def test_retriangulated_is_same(self):
        t = cube(10.0)
        m = [(t[:, 0] + t[:, 1]) / 2, (t[:, 1] + t[:, 2]) / 2, (t[:, 2] + t[:, 0]) / 2]
        fine = np.concatenate([np.stack(x, 1) for x in ((t[:, 0], m[0], m[2]), (m[0], t[:, 1], m[1]),
                                                        (m[2], m[1], t[:, 2]), (m[0], m[1], m[2]))])
        r = meshcmp.compare(self.path("a.stl", t), self.path("b.stl", fine), samples=2000)
        self.assertLess(r["dist_a_to_b_mm"]["p95"], 1e-6)     # exact on faces
        self.assertLess(r["dist_a_to_b_mm"]["max"], 0.01)     # cube corners: nearest samples on other faces
        self.assertEqual(r["b"]["boundary_edges"], 0)
        self.assertEqual(r["verdict"], "same form")


if __name__ == "__main__":
    unittest.main()
