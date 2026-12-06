# Seed 01: Rock

A river stone, worked by hand. Heavy rocky top, quiet underside, exact smooth bore.
Chisel facets and chipped shards sit on a slim wandering band. 50 on every control is the studio look.
What each control looks like, with the commands to see it: `LOOK.md`.

## Controls (0-100, 50 = studio look; each has a seed `<name>_seed`, 0-99999)
| control | physical effect |
|---|---|
| form | how rocky: lump and strand amplitude (`form_intensity` 0.65 to 1.35). Eases about 15% when flow and mass are both high |
| cuts | number of chisel cuts (5 to 20) and how far neighbours merge into fins |
| flow | how the band wanders and leans: sway 0.15 to 0.9 mm, roll 4 to 14 deg, edge wobble |
| mass | UI x 0.6 = engine mass (`MASS_UI_TO_ENGINE`). UI 0-83: heavier top (wall 2.9 to 3.7 mm, width 4.2 to 5.2; at 50 about 60% of the way). UI 83-100: the top squares off (`top_square` 0 to 1) |
| shards | chipped facets: depth 0.15 to 0.6 mm, coverage, smaller and crisper cells |

form_seed and mass_seed combine into one lump seed. Each other seed re-rolls only its layer.

## Engine
Stage 1 builds a band: one cross-section per angle around the ring, each an outline of vertices (`B`).
Stage 2 gives every vertex one displacement `D` along its normal: lumps and strands, shards, terrace.
Chisel cuts are planned as convex 3D wedges (`CUT_MODE = "boolean"`). The wedges travel to
`cut_worker.py`, which subtracts them with manifold3d. Cut faces come out flat with straight edges.
The old grid mode (`CUT_MODE = "grid"`, 2D cuts per section) still exists as a fallback.
Results are cached by stage: base, form, cutplan. Moving one control only reruns the later stages.

## Map of `rock_ring.py` (2353 lines, current line numbers)
| lines | section | key names |
|---|---|---|
| 1-77 | docstring: controls, Grasshopper setup, info JSON | |
| 86-177 | `PARAMS` table (engine parameters, defaults, ranges), density | `DENS_SILVER` |
| 178-256 | math helpers | `smin`, `smax`, `soft_relu`, `v_rot` |
| 258-456 | deterministic random and noise | `Rng`, `Perlin`, `Worley` |
| 457-572 | coarse noise fields on a stride, then interpolated | `coarse_fields`, `Sampler` |
| 573-894 | stage 1: base band, flow, square top | `build_base`, `_square_extra`, `ring_inner_diameter` |
| 895-1094 | stage 2 form: displacement value per vertex | `form_lumps_strands` 982, `form_shards` 1041, `form_terrace` 1081 |
| 1095-1498 | cut geometry (grid mode) | `_cut_spec` 1150, `_cut_bridges`, `_apply_cut` 1228, `form_cuts` 1483 |
| 1499-1687 | assemble, edge rounding, cleanup | `build_organic` 1499, `_round_edges` 1536, `_reproject`, `_dezigzag` |
| 1688-1727 | cache keys per stage | `BASE_KEYS`, `FORM_KEYS`, `CUT_KEYS`, `complete_params` |
| 1728-1846 | pipeline | `generate` |
| 1847-2040 | boolean cut planning | `CUT_MODE` 1854, `cut_planes` 1858, `cut_plan` 1950, `core_tube` 1988, `quad_splits` |
| 2041-2162 | website layer: five controls to engine parameters | `FIXED`, `map_controls` 2085 |
| 2163-2246 | `build_ring` (info JSON), `_LRU`, `write_stl` | `VERSION` 2044 |
| 2247-2353 | Grasshopper glue, command line test | `_gh_main`, `IN_GH` |

`cut_worker.py` (208 lines) is the manifold3d side. Its stdin/stdout protocol is in its docstring.

## Runtime constraints
* `rock_ring.py` is pure standard library (`math`, `bisect`). It runs on PyPy and CPython.
* It is also pasted whole into a Grasshopper Python 3 component. Keep it ONE file:
  no new imports, no splitting into modules, no numpy.
* Boolean cuts need `cut_worker.py` on regular Python with numpy and manifold3d. `server.py` starts it.
* Same inputs must give the same ring on any machine. Use the built-in `Rng`, never `random`.
* Quality 0/1/2 = 0.32 / 0.20 / 0.08 mm grid (`QUALITY_RES`). The docstring still says 0.12 mm for export.

## Castability rules enforced
* Walls never under 1.9 mm (`min_wall`), 1.8 mm at the bottom of the shank, width not under 1.8 mm.
  Floors are never scaled with ring size.
* The bore is an exact cylinder for the ring size.
* Cuts stop above a protected core and never expose it (`core_tube`, `cut_stop`).
* Features scale with ring size; walls scale at 60% of the bore change.

## Known sharp edges
* `server.py` keeps the cut mode in step: quality for rock is 0 when `CUT_MODE == "boolean"`.
* A change to `map_controls()` needs `index.html` `META` updated, and may change shared specimen codes.
* The all-max ring (every control 100) is the thickest case. Check it after any mass or form change.
* Ring size 3 shrinks the bore; check wall and cut size there.
* Changing `PARAMS` defaults or any FIXED value changes every ring, including the studio look at 50.
