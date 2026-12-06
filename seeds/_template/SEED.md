# Seed 0N: <Name>

<Two lines: the natural process and the character. Owner's words where possible (CONCEPT.md section 2).>
What each control looks like, with the commands to see it: `LOOK.md`.

## Controls (0-100, 50 = studio look; each has a seed `<name>_seed`, 0-99999)
| control | physical effect (engine parameter and range, from `map_controls`) |
|---|---|
| | |

## Engine
<How the form is built: representation, stages, what is cached by which keys. Axes: ring in XZ, finger along Y, top at +Z.>

## Map of `<name>_ring.py` (N lines, current line numbers)
| lines | section | key names |
|---|---|---|
| | | |
Refresh with: `grep -n "^def \|^class \|^[A-Z_]* = " seeds/<name>/<name>_ring.py`

## Runtime constraints
* <pure stdlib (PyPy, runs in the server) or numpy (system python3, via `design_worker.py`)>
* Same inputs, same ring on any machine: a seeded own RNG, never `random` or `numpy.random`.

## Castability rules enforced
* <min wall, min feature, min gap, no sealed voids or floating pieces, exact bore: where each is enforced>

## Known sharp edges
* A change to `map_controls()` needs `index.html` `META` updated, and may change shared specimen codes.
