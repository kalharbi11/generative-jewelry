# Desert notes
Format: `YYYY-MM-DD  what was tried or decided, one or two lines; numbers if you have them.` Newest first.

2026-12-08  Owner: crests read as horizontal ribs, scale too weak, melt blurred everything. New 6th control `angle` (crests across -> diagonal -> along the ring, 0-80 deg). Melt now only rounds crests (`dune_round`), no warp, heights kept. Ridge = slip-face steepness. Scale 2-14 mm and dune height grows with it. Site grid uses `--n` columns.

2026-12-08  Dunes rebuilt: `dunes()` is now transverse dune waves (gentle windward slope, slip face), a whole number around the ring, so big scale no longer piles relief on one side. Scale 2.5-9 mm. Lace off; lace slot is now Wind (sinuous, crossing crests). ~5.3-5.7 g.

2026-12-08  Owner: smoother, scalable dunes, no erosion. `erosion` slot now drives `dune_size` 3-14 mm (site label Scale); caves/honeycomb off; ridge and melt mapped softer. 5.39 / 5.15 / 4.83 g at scale 0/50/100. Site names: Desert -> Dunes, Rock -> Quarry (labels only).

2026-11-30  Open, found by `studio check`: (1) `min_wall_mm` is a reporting quirk at live quality (1.19; the mesh wall is 1.25) and reads 0.0 at export quality, so the number is broken; (2) exports are closed but have 38-96 non-manifold (pinched) edges; (3) bore banding is viewer shading, the bore is an exact cylinder; (4) the boxy cups are real geometry: honeycomb cells sit on a jittered grid. Nothing changed yet; owner to decide.
2026-11-30  SEED.md ranges corrected from `map_controls` (dune amp 0.9-2.8 mm, melt 0.08-0.40, caves 0-0.9). Baseline sweeps in LOOK.md: box-edged cups at form 100 and erosion 100 read machined; open issue.
2026-10-20  `desert_ring.py` 0.1 added in one upload: dunes, lace, caves, honeycomb, melt, lost-wax finish, surface nets. No other history yet.
