"""rules of studio/review.py that need no server and no browser"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import review  # noqa: E402


def info(**kw):
    d = {"ok": True, "error": None, "min_wall_mm": 2.0, "min_wall_floor_mm": 1.9, "ring_size": 8.5,
         "inner_diameter_mm": round(review.expected_bore(8.5), 3), "weight_g": {"silver925": 6.5}}
    d.update(kw)
    return d


class Rules(unittest.TestCase):
    def test_judge_build(self):
        self.assertEqual(review.judge_build("rock", info())[0], "PASS")
        self.assertEqual(review.judge_build("rock", info(min_wall_mm=1.85))[0], "FAIL")
        self.assertEqual(review.judge_build("rock", info(ok=False, error="boom"))[0], "FAIL")
        self.assertEqual(review.judge_build("rock", info(inner_diameter_mm=19.0))[0], "FAIL")
        self.assertEqual(review.judge_build("rock", info(weight_g={"silver925": 20}))[0], "WARN")
        # desert's one-voxel slack: 1.19 against 1.25 passes, 1.0 does not
        self.assertEqual(review.judge_build("desert", info(min_wall_mm=1.19, min_wall_floor_mm=1.25))[0], "PASS")
        self.assertEqual(review.judge_build("desert", info(min_wall_mm=1.0, min_wall_floor_mm=1.25))[0], "FAIL")

    def test_worst(self):
        self.assertEqual(review.worst("PASS", "WARN", "PASS"), "WARN")
        self.assertEqual(review.worst(), "PASS")

    def test_meta_block_and_source(self):
        html = "const META = {\n rock: {\n  form: { a },\n  cuts: { b },\n },\n desert: {\n  lace: { c },\n },\n};\n"
        self.assertIn("cuts", review.meta_block(html, "rock"))
        self.assertNotIn("lace", review.meta_block(html, "rock"))
        self.assertIn("lace", review.meta_block(html, "desert"))
        self.assertIsNone(review.meta_block(html, "ghost"))
        src = "x = 1\ndef map_controls(a=1):\n    return a\n\n\ndef other():\n    pass\n"
        self.assertEqual(review.function_source(src, "map_controls").strip(), "def map_controls(a=1):\n    return a")

    def test_look_views(self):
        views, found = review.look_views("rock", ["form", "flow", "nonexistent"])
        self.assertTrue(found)
        self.assertEqual(views["flow"], "under")
        self.assertEqual(views["nonexistent"], review.DEFAULT_SWEEP_VIEWS)
        views, found = review.look_views("no_such_seed", ["form"])
        self.assertEqual((views, found), ({"form": review.DEFAULT_SWEEP_VIEWS}, False))


if __name__ == "__main__":
    unittest.main()
