# Desert (Dunes): how it looks
2026-12-08: erosion is now Scale and ridge/melt are softer; only the erosion row below is re-shot.
From real sweeps, 2026-11-30, `desert_ring 0.1`, all seeds 0, size 8.5. Numbers: silver weight, band width.
The studio look (all 50): 4.43 g, min wall 1.19 mm (grid effect, see SEED.md), width 2.5 to 6.5 mm.
Lighter and wider-topped than Rock (6.47 g): a low dune crest on a thin band.

## Controls at 0 / 50 / 100
| control | 0 | 50 | 100 | best views |
|---|---|---|---|---|
| form | low smooth crest, a few pits; 3.43 g, top 5.1 mm | studio look | tall jagged crest, dunes reach down the sides; 6.04 g, top 7.6 mm | `hero,detail` |
| ridge | broad soft swells; 5.0 g | rounded dunes | more, sharper small crests; 4.2 g. Subtle at 256 px | `detail` |
| melt | crisper, more defined bumps; 4.57 g | soft | smoother, flowing skin, less detail; 4.23 g. Subtle at 256 px | `detail` |
| erosion (Scale) | fine close ripples; 5.39 g | rolling dunes; 5.15 g | a few broad smooth swells; 4.83 g | `hero,detail` |
| lace | plain smooth shank; 4.24 g, bottom 2.2 mm | barely visible | strands and see-through gaps on the underside; 4.56 g | `under` (the only clear view; `low` barely shows it) |

Notes:
* Form is the big lever (3.4 to 6.0 g). Ridge and melt are quiet: use `--size 384` and `detail` to judge them.
* Min wall reads 1.19 mm on every ring except erosion 0 (1.36). It does not track the controls.
* Lace adds weight (strands thicken the underside) rather than removing it.
* Cold desert builds take 1.3 to 3.7 s (form 100 slowest); sweeps take 13 to 22 s.

## Reproduce
```
python studio/studio.py sweep desert form    --steps 0,50,100 --views hero,detail --size 256
python studio/studio.py sweep desert ridge   --steps 0,50,100 --views detail --size 384
python studio/studio.py sweep desert melt    --steps 0,50,100 --views detail --size 384
python studio/studio.py sweep desert erosion --steps 0,50,100 --views hero,detail --size 256
python studio/studio.py sweep desert lace    --steps 0,50,100 --views hero,under --size 256
```
Sheets land in `studio/.cache/shots/`. Do not commit them.

## Good versus failed
Good: a sculpted wind-worn top that softens into a thin, quiet band; cups and caves look worn
in, with soft rims; the underside is plain or, with lace, opens into a few organic strands.
Reads as sand and heat, clearly different from Rock's chisel and chip.

Failed, watch for:
* square, box-edged cups (visible at form 100 and erosion 100 in `detail`): they read as machined,
  not worn. This is the seed's main open visual issue.
* jagged spikes on the crest at form 100 that look like noise, not dunes.
* lace that looks like holes punched in a plain band rather than strands.
* a fine stippled, orange-peel texture on smooth areas, visible at `--size 384` in `detail`;
  check whether it is voxel noise or the viewer before judging the surface.
* fine horizontal banding inside the bore in the `low` view (seen on every lace step); the bore should
  read as a smooth cylinder.
* see-through gaps or floating bits near the bore (the finish stage should prevent both).
