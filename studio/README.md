# Studio tools

Build a ring, read its numbers, take screenshots, check and review a seed. No browser to open, no
port 8000. It runs a private copy of `server.py`, so what you see is what the website shows.

## Commands

```
python studio/studio.py info   rock                        # controls, seeds, size range
python studio/studio.py build  rock cuts=80 size=7         # numbers, JSON (about 1 s)
python studio/studio.py build  rock + desert --brief       # one line of numbers per ring
python studio/studio.py shot   rock cuts=80 --views hero,top --size 256
python studio/studio.py sweep  rock cuts --steps 0,50,100 --views detail --size 256
python studio/studio.py stl    rock cuts=80 -o /tmp/ring.stl    # production STL
python studio/studio.py compare before.stl + rock cuts=60  # same form or different?
python studio/studio.py bench  rock desert --runs 3        # cold build and export timing
python studio/studio.py check                              # castability of every seed, no model
python studio/studio.py review rock cuts=80                # scripted review folder, no model
python studio/studio.py stop                               # stop the private server
```

Measured here (CPython server, no PyPy): `build` about 1 s cold, 0 when cached; a sheet of
3 rings x 2 views at 256 px 13 to 22 s; `stl` about 11 s (rock) to 27 s (desert); `compare`
about 27 to 45 s; `check` about 100 s; `review` about 3 to 4 minutes.

## build

Plain `build` prints pure JSON, so it pipes into a JSON parser: one object for one ring, a list for
several. Each object has `ring` (the full ring code), weight (silver, 14k, 18k), `min_wall_mm`,
`min_wall_floor_mm`, `band_width_mm`, `inner_diameter_mm`, `faces`, `mesh_bytes`, `volume_cm3`.
`wall_ms` is the real time of this call; `ms` is 0 and `cached` true when the server's cache answered.
A failed build gives `"ok": false` and an `error`, and the command exits 1.

`--brief`: one line per ring, `code  weight  wall (floor)  width  faces  ms`.

## Ring syntax

`<design>[:<specimen code>] [control=0..100] [control_seed=N] [size=N]`

* Designs: `rock`, `desert`. Controls and seeds: run `info <design>`.
* Missing controls are 50, seeds 0, size 8.5.
* A specimen code sets everything at once: `rock:50-59-84-17-51/0.3.0.0.0/8.5`
  (controls, seeds, size). Extra `control=` words after it override.
* `+` starts the next ring: `shot rock cuts=20 + rock cuts=80`. A new design
  name also starts a new ring: `shot rock desert`.
* `build` takes several rings; `stl` uses the first ring only.

## Shots

One PNG per call: one row per ring (its code on a line above it), one column per view, each view
named in its top-left corner. Files land in `studio/.cache/shots/MMDD_HHMMSS.png`, or where `-o` says.
The command prints the path and, per ring, weight, wall and width.

* `--size N` pixels per view (default 384). Use 256; 384 for subtle controls.
* `--views a,b,c` (default `hero,front,top,detail`), comma separated.
* Named views: `hero` (3/4 from above), `front`, `back`, `left`, `right`, `top`,
  `under`, `low` (3/4 from below), `rear`, `detail` (close, upper band),
  `macro` (closer), `crown` (close, from the front).
* Any view can end in `@k`, a distance factor: `top@0.6` is closer, `hero@1.4` further away.
* Custom direction: `x/y/z`, with slashes, optionally `@k`: `--views detail,1/0.2/0.5@0.6`.
  The camera sits in direction (x, y, z) from the ring, in the viewer's frame: y up, z to the front
  (`front` is `0/0/1`, `top` is `0/1/0`, `hero` is `2.6/1.7/3.9`).
* At 256 px `hero` and `top` show mostly the outline. Surface reads in `detail`; Rock `flow` and
  Desert `swell` show best from `under` and `hero`/`front`. Each seed's `LOOK.md` names the best views per control.

Shots use the site's own `index.html` viewer, with its lighting and material.

## sweep

`sweep <design> <control> [other control=value ...] [--steps 0,25,50,75,100] [--views hero,top] [--size 384] [-o file]`

One sheet, one row per step of one control, the other controls held where you put them
(`sweep rock cuts mass=80`), plus a line of numbers per step. The design may be a specimen code
(`sweep rock:50-59-84-17-51/0.3.0.0.0/8.5 flow`).

## compare

`compare A + B [--tol 0.02] [--samples 20000]`, each side an `.stl` path or a ring. A ring is exported at
production quality to `studio/.cache/cmpA_...` / `cmpB_...` (each side its own file, so `compare rock + rock`
really builds twice). Prints JSON from `studio/meshcmp.py`: triangles, bounding boxes, volume and area of
each, `boundary_edges` and `nonmanifold_edges`, surface distance both ways (mean, p95, max, mm),
and a `verdict`: `same form` when the larger p95 distance is under `--tol` and the volume differs
under 0.5 %, else `different`.

Use it to prove a faster generator makes the same ring: `stl rock -o /tmp/before.stl`, change the code,
then `compare /tmp/before.stl + rock`. Checked: `rock + rock` gives 0.0 and `same form`; `rock + rock cuts=60`
gives volume -1.4 % and `different`; a one-control change on Desert (old `lace=55`, measured before the 0.2 rebuild) gave p95 0.03 mm and `different`.

How the distance works: points sampled on one surface are matched to the nearest triangles of the other
(via its triangle centroids and dense samples), then the exact point-to-triangle distance is taken. A
re-triangulated copy of the same surface reads about 0. scipy is used when installed, else a numpy grid.
`python studio/meshcmp.py a.stl b.stl` runs it on two files directly.

## bench

`bench <ring ...> [--runs 3] [--no-export]`. For each run the private server is restarted (its result
cache is empty) and a decoy build of the same ring at another size replaces the stage caches the server's
warm-up filled; then the timed `/generate`. Prints `live_ms_min`, `live_ms_median`, `faces`, `export_ms`,
`stl_bytes`, `stl_triangles`, `peak_rss_mb` (the sum of the peak memory of the server's processes) and
`server_python`. The live site runs rock on PyPy, so rock's live time on CPython here is slower than on the
site. bench restarts the private server: do not run it while you take shots in another window.

## check (no model)

`check [design ...] [--quick] [--no-export]`. Every available seed (or the ones named): live builds at
default, all controls 0, all 100, default at sizes 3 and 16, all 100 at size 3, all 0 at size 16; production
exports of the default ring and of all 100 at size 3 (`--quick`: the default ring only). FAIL on a build
error, a reported wall under the seed's floor, a bore that does not match the size, or an export with open
edges. WARN on weight out of range and on non-manifold edges (closed, but pinched where two parts touch).
Exit 1 on any FAIL. CI runs `check --quick` (`.github/workflows/check.yml`).

## review (no model)

`review <ring> [-o dir] [--before <stl or "ring">] [--views ...] [--size 256] [--runs 2] [--no-shots]`

Writes a folder (default `studio/.cache/review/<design>_<time>/`) with `report.md`, `report.json` and
small PNG sheets. `report.md` starts with a summary table; each section ends in PASS, WARN or FAIL, computed
by rule:

1. Build numbers of the ring.
2. Castability: the check rings around this ring (extremes, sizes 3 and 16).
3. Sheets: `ring.png` (the ring, `hero,front,under,detail`) and one `sweep_<control>.png` per control at 0, 50,
   100, in the views the seed's `LOOK.md` names (else `detail,under`). Rendered, not judged.
4. Site sync: `index.html` `META` keys against the seed's controls (exact), and each readout's
   `(a + b * t)` numbers searched for in `map_controls()` (a pattern match; readouts that are words or
   curves cannot be checked by script, and the report says so).
5. Speed and size: cold live build, export time, STL size, peak memory.
6. Export watertight.
7. With `--before`: the `compare` verdict (WARN when the form changed: fine if that was the point).

All thresholds sit in one table, `LIMITS` at the top of `studio/review.py`, with per-seed overrides.
On GitHub, `/check <seed> [ring]` runs this and posts the table; `/review` adds one model pass that
writes the final report from it (`docs/async-jobs.md`).

## How it works

* The first call starts `server.py` on `127.0.0.1:8765`, in the background,
  with `FIELD=0` and no `EXPORT_KEY`. Later calls reuse it.
* Auto-restart: before each call, the newest `*.py` in the root and under
  `seeds/` is compared with the server start time. If you edited a generator,
  the server restarts by itself. Cached stages are dropped with it.
* three.js: `shot.js` intercepts the viewer's jsdelivr three.js requests in
  Playwright and answers them from `studio/node_modules/three`. Nothing is
  fetched from the net. Google Fonts are blocked, so text uses a fallback font.
  The first `shot` runs `npm install` in `studio/` (three 0.170.0).
* Playwright must be importable by node (global install or `studio/node_modules`).
* `/export` also saves a copy in `exports/` (ignored by git), as on the site.

## Settings

* `STUDIO_PORT` (default 8765): port of the private server. Each port has its own state and log
  (`server.json` / `server.log` for 8765, `server-<port>.json` / `.log` otherwise), so two
  sessions (or a `bench` and a designer) can run side by side on different ports.
* `STUDIO_PYTHON`: interpreter for the server. Default is `pypy3` if found,
  else the python running `studio.py`. Rock runs fastest on PyPy; desert and
  the rock cut worker use `python3` with numpy (and manifold3d for rock).

## Tests

`python -m unittest discover -s studio/tests -v` (meshcmp; no server, no browser).

## Troubleshooting

* Read `studio/.cache/server.log`. It has the server start-up lines and one
  line per build (with timing).
* "server did not start": the log tail is printed. Usual cause: a syntax
  error in a generator, or a missing module (`pip install -r requirements.txt`).
* "ring did not finish": the page got an error from the build. Run `build`
  for the same ring to see the message.
* `"ok": false` in `build`: the generator raised. The message is in `error`.
* "unknown view": the message lists the names and the `x/y/z@k` form.
* Stuck or odd state: `python studio/studio.py stop`, then run again.
* Port in use: set `STUDIO_PORT`.
* Cache files live in `studio/.cache/` (ignored by git).
