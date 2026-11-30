# Rock notes
Format: `YYYY-MM-DD  what was tried or decided, one or two lines; numbers if you have them.` Newest first.

2026-11-30  Stale text: the docstring and `server.py` comments say export resolution 0.12 mm; exports use 0.08 (`QUALITY_RES`). Comments not yet corrected.
2026-11-30  Trial (workflow test, reverted): `shard_depth` 0.15+0.45t -> 0.15+0.35t. shards=100: 6.13 -> 6.26 g, wall 1.913 -> 1.941, surface p95 0.075 mm (`compare`). Not judged; owner's call.
2026-11-30  SEED.md mass row corrected: UI x 0.6 = engine, top squaring starts at UI 83, not 50. Baseline sweeps in LOOK.md.
2026-11-11  `map_controls`: mass maths refactored (UI 0-100 maps to engine 0-60, `MASS_UI_TO_ENGINE`); index.html mass readout followed.
2026-10-28  v1.6: chisel cuts became real 3D booleans (manifold3d, `cut_worker.py`); flat faces, crisper shards, natural finish with no exposed core.
2026-10-28  v1.5: square top over mass 50-70 (`top_square`); v1.4 added the mass control with the squared top and crisp-crease shading.
2026-10-20  Early uploads: five-control website layer, seeds per control, quality levels, Grasshopper glue.
2026-10-19  File renamed `rock ring.py` to `rock_ring.py` (spaces break the server).
