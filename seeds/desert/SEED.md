# Seed 02: Desert (shown on the site as Dunes)

Only dunes: one sand surface wrapped round the finger, on a band heavy at the top and quiet at the bottom.
Lace, caves, honeycomb, angle and wind are gone (redesigned 2026-12-09, `desert_ring 0.2`).
The bore stays an exact cylinder. What each control looks like, with the commands to see it: `LOOK.md`.
Old 6-value Desert codes no longer mean the same ring.

## Controls (0-100, 50 = studio look; each has a seed `<name>_seed`, 0-99999)
| control | physical effect |
|---|---|
| scale | dune size `dune_size` 1.5 / 4.8 / 18 mm (1.5 * 12^(t^1.1)): fine sand texture to one dune as the form. Detail levels `dune_oct` follow (2 to 4.5) |
| height | relief as a share of dune size 10 / 23 / 36 % (`dune_amp`, soft cap 2.6 mm), and a soft ceiling `relief_max` 2.3 mm on outward relief |
| crest | ridge mix `dune_ridge` 0.08 to 0.80 and valley power `dune_pow` 1.0 to 2.8 together: round soft swells to knife crests over broad flats |
| swell | the big landform the dunes ride on: `swell_amp` 0 to 2.2 mm, `swell_tex` 0 to 0.9 (dunes strongest on its highs, calm lows), `swell_size` 2.2 x dune size, clamped 12-34 mm |
| melt | one global softening of the relief, last: gaussian `melt` 0 / 0.21 / 0.83 mm at scale 50 (t^2 * min(0.25 + 0.12 * size, 1.1)). Surface only: the band keeps its weight and wall |

Seeds: `scale_seed`, `height_seed`, `crest_seed` combine into the dune pattern; `swell_seed` re-rolls the big
landform; `melt_seed` re-rolls the flow (light warp) field (`warp_seed` = 47 + melt_seed). Numbers in `map_controls()` are the truth if this table disagrees.

## Engine
A 3D density field `rho` (metal where rho > 0) on a cylindrical grid: around the ring (theta, periodic),
across the band (y, finger axis), outward from the bore (s). Surface nets turns `rho = 0` into a closed quad mesh.
The base section is a superellipse dome. The dune field is ridged fbm noise (same formula family as
`projects/rock_field` terrain and macro), sampled in 3D at the base surface point and applied as a displacement
along rays from the bore centre line. It wraps over the band edges and has no built-in direction
(light warp only: 0.25 dunes, 0.3 swell).
Stages, cached by `STAGE_KEYS` (moving one control reruns only the stages after it): `dunes` (noise fields),
`band` (melt, voxel solid, core, liner), `finish`, `mesh`. Axes as rock: ring in XZ, finger along Y, top at +Z.

How it sits on the ring (as Rock):
* relief share 100 % top, 45 % sides, 30 % bottom (`side_relief`, `bottom_relief`)
* fades to 0 over the last 1 mm above the bore edge (`edge_ramp`)
* band sides calmer than the top (`side_calm` 0.3)
* crest lines fade down the sides (`crest_focus` 2.2): the narrow lower band carries only the smooth swell
* lows land on the protected core with a smooth union (`land_soft` 0.5), no crease

## Map of `desert_ring.py` (857 lines, current line numbers)
| lines | section | key names |
|---|---|---|
| 1-56 | docstring: idea, controls, lost-wax rules; imports | `VERSION` 57 |
| 57-70 | constants | `CONTROLS`, `SEEDS`, `RING_SIZE`, `QUALITY_RES` |
| 71-185 | helpers and random | `clamp`, `smin`, `smax`, `_Rng`, `Perlin` (numpy) |
| 186-273 | grid operators | `gaussian`, `edt_capped`, `connected_to` |
| 274-334 | grid, section profile | `Grid`, `profile` 315, `_ray_radius` |
| 335-415 | noise fields and dune table | `_fbm`, `_landform` 352, `dune_table` 372, `stage_dunes` |
| 416-520 | band (melt, weight governor, solid, core, liner), lost-wax finish | `stage_band` 416, `stage_finish` 469 |
| 521-619 | surface nets, volume | `surface_nets`, `signed_volume` |
| 620-685 | stage cache keys, pipeline | `STAGE_KEYS`, `relief_bounds`, `generate` 639 |
| 686-796 | website layer | `FIXED` 686, `map_controls` 711, `build_ring` 761 |
| 797-857 | `_LRU`, STL | `_LRU`, `stl_bytes` |

## Runtime constraints
* numpy only. No scipy, no `numpy.random` (use `_Rng`, so results repeat on any machine).
* Runs on CPython. Under the server it runs in `design_worker.py` on system `python3`
  (the server itself is on PyPy). Do not install numpy into PyPy.
* Same website API as rock: `CONTROLS`, `SEEDS`, `RING_SIZE`, `VERSION`, `map_controls`,
  `build_ring(cache=...)`, `_LRU`.
* Voxel size by quality 0/1/2: 0.17 / 0.13 / 0.08 mm. Live build about 0.75 s cold at size 8.5
  (size 16: 1.1-1.4 s). Export is watertight, about 6.5 s.

## Castability rules enforced (in `stage_finish`, after every other step)
* Protected core never carved: wall >= `core_t` 1.25 mm, width >= `core_w` 2.4 mm.
* Metal thinner than `min_feat` 0.55 mm is removed (opening).
* Air gaps narrower than `min_gap` 0.45 mm are closed (closing).
* Sealed internal voids filled, floating pieces removed (`connected_to`).
* A closed inner liner (`liner_t` 0.7 mm) keeps the bore skin solid.

## Measured (2026-12-09, size 8.5, live quality)
* Default 5.80 g silver, min wall 1.53 (floor 1.25), width 2.68-6.36 mm. All 0: 4.39 g. All 100: 6.86 g.
* Heaviest corner (scale 75-100, height 100, crest 0, swell 100): 7.7 to 7.9 g with the governor at 0.72 to 0.93 (9.5 g without it). Tallest wall about 4.2 mm.
* Size 3 default 3.23 g; size 16 default 11.24 g. A light governor (`budget_g`, 8 g at US 8.5, in `stage_band`) scales back only the outward relief when a ring would be heavier; the info JSON reports it as `governor` (1.0 = untouched).

## Known sharp edges
* The rules act on a voxel grid, so they are only as exact as `res`. Re-check wall and weight at export quality.
* Scale and swell are the weight levers (scale 0 to 100: 5.4 to 7.3 g; swell 0 to 100: 4.7 to 6.9 g). At scale 100 one dune is the whole top, so the weight swings with the seed (4.5 to 8 g).
* Melt does not change weight.
* `index.html` `META` (desert) must match `map_controls()`.
