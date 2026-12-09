# Desert (Dunes): how it looks
2026-12-09: full redesign, `desert_ring 0.2`, five controls. Sheets from the scripted review
(`studio/.cache/review_desert/`), all seeds 0, size 8.5, `detail` and `under` views at 256 px.
Numbers: silver weight from `build`, one control moved, the rest at 50.
The studio look (all 50): 5.80 g, min wall 1.53 mm, width 2.7 to 6.4 mm. Smooth sand surface, a few
soft ridges over the top, a calm band below. Rock is 6.47 g.

## Controls at 0 / 50 / 100
| control | 0 | 50 | 100 | best views |
|---|---|---|---|---|
| scale | fine dense dimples, hammered look; 5.42 g | a few lumpy dunes, 4.8 mm; 5.80 g | one broad smooth dune across the top, wider and taller band; 7.29 g, width to 6.8 mm | `detail,under` |
| height | shallow, quiet top; 5.47 g | studio look | deeper dunes, ridges stand out; 6.08 g. Mild at 256 px | `detail` |
| crest | round soft swells; 6.07 g | studio look | sharper crest lines, more knobby ridges; 5.62 g. Subtle at 256 px | `detail`, 384 to judge |
| swell | even band, texture only, thin top; 4.72 g | studio look | big rolling mass, thick top with dunes on its highs; 6.90 g, tallest wall 3.9 mm | `hero,under` |
| melt | crisp creases and small bumps; 5.80 g | slightly softened | smooth flowing skin, relief mostly gone; 5.79 g | `detail` |

Notes:
* Scale and swell are the big levers (about 2 g each). Height is mid (0.6 g). Crest and melt barely move weight.
* Melt changes the look only. Weight at 0 and 100 is the same.
* Under `under`, swell and scale show as a wavy bottom edge; `detail` shows the top relief best.
* Min wall reads 1.53 mm at size 8.5 on every extreme: the core sets it, not the controls.
* Cold builds about 0.75 s; the review ran all five sweeps in about 55 s.

## Reproduce
```
python studio/studio.py sweep desert scale  --steps 0,50,100 --views detail,under --size 256
python studio/studio.py sweep desert height --steps 0,50,100 --views detail --size 256
python studio/studio.py sweep desert crest  --steps 0,50,100 --views detail --size 384
python studio/studio.py sweep desert swell  --steps 0,50,100 --views hero,under --size 256
python studio/studio.py sweep desert melt   --steps 0,50,100 --views detail --size 256
```
Sheets land in `studio/.cache/shots/`. Do not commit them.

## Good versus failed
Good: smooth sand surfaces with a few crisp crest lines; quiet sides and bottom; crests in no fixed
direction. Reads as wind-formed sand, clearly different from Rock's chisel and chip.

Failed, watch for:
* thin fins poking past the band edges (high height with high crest).
* knobs like vertebrae along the narrow lower band: it should carry only the smooth swell.
* a rugged rock look at high crest with small scale: it should stay sand.
* a fine stippled, orange-peel texture on smooth areas: this is viewer shading; check at `--size 384`
  and in the numbers before judging the surface.
* see-through gaps or floating bits near the bore (the finish stage should prevent both).
