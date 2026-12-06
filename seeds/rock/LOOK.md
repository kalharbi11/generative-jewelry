# Rock: how it looks
From real sweeps, 2026-11-30, `website_ring 1.6`, all seeds 0, size 8.5. Numbers: silver weight, min wall.
The studio look (all 50): 6.47 g, min wall 1.95 mm, width 3.0 (bottom) to 5.9 mm (top).

## Controls at 0 / 50 / 100
| control | 0 | 50 | 100 | best views |
|---|---|---|---|---|
| form | calmer band, small lumps; 6.42 g, top 5.4 mm wide | studio look | lumpier, wider top (6.4 mm); 6.67 g | `top,detail` |
| cuts | few chisel cuts, mostly soft rock skin; 6.67 g | a handful of flat facets on the top | top covered in many small flat facets and fins, reads cut glass-like; 5.98 g | `detail` (best), `top` |
| flow | band almost round and level | slight wander | band waves and leans; seen from below the edge snakes. Weight same (6.51 g) | `under`, `front` (invisible in `top,detail`) |
| mass | slim, light top; 5.5 g, top 5.3 mm | heavier rounded top | top squares off into a flat signet-like block; 9.69 g, top 6.8 mm | `detail`, `front` |
| shards | smooth lumps, few chips; 6.77 g, wall 2.04 | chipped patches | crumpled, chipped all over the top; 6.13 g, wall 1.91 | `detail` |

Notes:
* Min wall stays 1.91 to 2.04 mm on every single-control extreme (floor 1.9). Mass is the only big weight lever.
* At `--size 256`, `hero` shows the silhouette only; surface reads in `detail`. `top` fills about a third of its tile.
* Cuts and shards both make flat facets at 100. Side by side they differ: cuts give larger, straight-edged planes;
  shards give small crumpled chips.

## Reproduce (about 14 s per sheet; `ms` 0 in the output means the build was cached)
```
python studio/studio.py sweep rock form   --steps 0,50,100 --views top,detail --size 256
python studio/studio.py sweep rock cuts   --steps 0,50,100 --views top,detail --size 256
python studio/studio.py sweep rock flow   --steps 0,50,100 --views front,under --size 256
python studio/studio.py sweep rock mass   --steps 0,50,100 --views top,detail --size 256
python studio/studio.py sweep rock shards --steps 0,50,100 --views top,detail --size 256
```
Sheets land in `studio/.cache/shots/`. Add `-o <path>` to name one. Do not commit them.

## Good versus failed
Good: reads as one stone from above, heavy top fading to a quiet slim shank, bore a clean circle.
Facets are few and deliberate against the soft lumpy skin; chips sit in patches, not everywhere.
At 50 nothing dominates: lumps, a few cuts, some chips.

Failed, watch for:
* cuts and shards both 100 (5.62 g, lightest seen): facets and chips everywhere, close to crumpled foil;
  the soft stone skin nearly gone. The edge of the range, not a target.
* form and mass both 100 (9.66 g, top 7.5 mm): a lumpy block on a band. The all-max ring is the
  thickest case; check wall there.
* sliver fins between merged cuts, or a cut that shows the smooth core tube.
* a shank wider or lumpier than the top (breaks heavy top, quiet underside).
