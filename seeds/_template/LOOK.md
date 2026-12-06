# <Name>: how it looks
From real sweeps, <date>, `<VERSION>`, all seeds 0, size 8.5. Keep under 60 lines.
The studio look (all 50): <weight> g, min wall <x> mm, width <bottom> to <top> mm.

## Controls at 0 / 50 / 100
| control | 0 | 50 | 100 | best views |
|---|---|---|---|---|
| | <what you see; weight> | | | |

Notes:
* <which control is the big weight lever; which ones are subtle and need `--size 384`>

## Reproduce
```
python studio/studio.py sweep <name> <control> --steps 0,50,100 --views <views> --size 256
```
Sheets land in `studio/.cache/shots/`. Do not commit them.

## Good versus failed
Good: <what a ring of this seed looks like when it works: silhouette, surface, underside, bore>.

Failed, watch for:
* <a visible defect, and the ring code that shows it>
