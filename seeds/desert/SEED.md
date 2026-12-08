# Seed 02: Desert (shown on the site as Dunes)

Wind and heat. Dunes on a heavy top, a molten folded skin, caves and honeycomb worn into the top,
and a lace of strands dissolving the underside. The bore stays an exact cylinder.
What each control looks like, with the commands to see it: `LOOK.md`.

## Controls (0-100, 50 = studio look; each has a seed `<name>_seed`, 0-99999)
| control | physical effect |
|---|---|
| form | master: dune amplitude 0.9 to 2.8 mm (`dune_amp`; the site readout shows 0.65 of it), top width 5.6 to 8.4, wall top 2.5 to 3.7, how far relief reaches down the sides; scales melt warp and cave size |
| ridge | gentle to steep slip faces: windward share `dune_asym` 0.5 to 0.85, trough power 0.9 to 1.7 |
| melt | knife to round crests only: `dune_round` 0.02 to 0.62; heights and spacing unchanged; fixed 0.1 mm skin softening |
| erosion | shown as **Scale** on the site: dune wavelength `dune_size` 2 to 14 mm (5.3 at 50), dune height x0.65 to x1.25, a whole number of crests around the ring. Caves and honeycomb are off (`cav_amt`, `hc_amt` 0); key kept so codes stay valid |
| angle | crest angle `dune_angle`: 0 across the band, 50 diagonal, 100 along the ring (0 to 80 deg) |
| lace | shown as **Wind**: `dune_wind` 0 to 1, straight parallel crests to winding, crossing dunes of mixed height. Lace is off (`lace_amt` 0); key kept |

## Engine
A 3D density field `rho` (metal where rho > 0) on a cylindrical grid: around the ring (theta, periodic),
across the band (y, finger axis), outward from the bore (s). Stages: band, lace, erosion, melt, finish.
Surface nets turns `rho = 0` into a closed quad mesh. Each stage is cached by `STAGE_KEYS`,
so moving one control only reruns the stages after it. Axes as rock: ring in XZ, finger along Y, top at +Z.

## Map of `desert_ring.py` (1075 lines, current line numbers)
| lines | section | key names |
|---|---|---|
| 1-52 | docstring: idea, controls, lost-wax rules | |
| 54-70 | constants | `CONTROLS`, `SEEDS`, `QUALITY_RES` |
| 71-185 | helpers and random | `smin`, `smax`, `_Rng`, `Perlin` (numpy) |
| 186-296 | grid operators | `gaussian`, `edt_capped`, `connected_to`, `sample` |
| 297-332 | grid | `Grid` |
| 333-457 | stage 1: profile, dunes, governed weight | `profile`, `dunes`, `stage_band`, `stage_band_governed` |
| 458-549 | stage 2: lace strands (Voronoi) | `stage_lace`, `_voronoi2` |
| 550-671 | stage 3: caves and honeycomb | `stage_erosion`, `_caves`, `_honeycomb` |
| 672-726 | stage 4: melt, then lost-wax finish | `stage_melt`, `stage_finish` |
| 727-825 | surface nets, volume | `surface_nets`, `signed_volume` |
| 826-889 | pipeline and stage cache keys | `STAGE_KEYS`, `generate` |
| 890-977 | website layer | `FIXED`, `map_controls` 915 |
| 978-1075 | `build_ring`, `_LRU`, `stl_bytes` | |

## Runtime constraints
* numpy only. No scipy, no `numpy.random` (use `_Rng`, so results repeat on any machine).
* Runs on CPython. Under the server it runs in `design_worker.py` on system `python3`
  (the server itself is on PyPy). Do not install numpy into PyPy.
* Same website API as rock: `CONTROLS`, `SEEDS`, `RING_SIZE`, `VERSION`, `map_controls`,
  `build_ring(cache=...)`, `_LRU`.
* Voxel size by quality 0/1/2: 0.17 / 0.13 / 0.08 mm. Export quality takes longer than the live preview; time it.

## Castability rules enforced (in `stage_finish`, after every other step)
* Protected core never carved: wall >= `core_t` 1.25 mm, width >= `core_w` 2.4 mm.
* Metal thinner than `min_feat` 0.55 mm is removed (opening).
* Air gaps narrower than `min_gap` 0.45 mm are closed (closing).
* Sealed internal voids filled, floating pieces removed (`connected_to`).
* A closed inner liner (`liner_t` 0.7 mm) keeps the bore skin solid.

## Known sharp edges
* The rules act on a voxel grid, so with a coarse grid they are only as exact as `res`.
  Re-check wall and weight at export quality, not only in the preview.
* `stage_band_governed` holds weight to `budget_g`; changing dune amplitude moves it.
* Default build reports `min_wall_mm` about 1.19, a little under `core_t` 1.25. It is a grid effect;
  watch it when touching the finish stage.
* Lace and honeycomb are the slowest and most fragile near `min_feat`. Test lace 100 and erosion 100 together.
* `index.html` `META` (desert) must match `map_controls()`.
