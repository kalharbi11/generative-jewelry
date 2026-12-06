# -*- coding: utf-8 -*-
"""
Speed test: run it with both interpreters and compare.

    python bench.py
    C:\\pypy\\pypy.exe bench.py

It mimics a customer session on one long-running server: a few warm-up
solves (PyPy's JIT needs them), then typical single-slider moves.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import glob  # noqa: E402
for _d in sorted(glob.glob(os.path.join(HERE, "seeds", "*", ""))):   # every seed folder is importable
    sys.path.insert(0, _d)
import rock_ring  # noqa: E402

cache = {}
print("%s %s" % (sys.implementation.name, sys.version.split()[0]))

t = time.time()
rock_ring.build_ring(cache=cache)
print("first solve (cold)      %.2f s" % (time.time() - t))

for v in (40, 60, 45, 55):                       # warm-up
    rock_ring.build_ring(cache=cache, form=v, mass=100 - v)

moves = [("form", 62), ("mass", 38), ("flow", 70), ("shards", 30), ("cuts", 75),
         ("cuts_seed", 1), ("shards_seed", 1), ("form_seed", 1), ("ring_size", 10)]
total = 0.0
for name, v in moves:
    t = time.time()
    rock_ring.build_ring(cache=cache, **{name: v})
    dt = time.time() - t
    total += dt
    print("  %-12s -> %-3s     %.2f s" % (name, v, dt))
    rock_ring.build_ring(cache=cache)           # back to defaults between moves
print("average slider move     %.2f s" % (total / len(moves)))
