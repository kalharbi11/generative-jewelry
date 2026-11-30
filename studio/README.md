# Studio tools

Build a ring, read its numbers, take screenshots. No browser to open, no port 8000.
It runs a private copy of `server.py`, so what you see is what the website shows.

## Commands

```
python studio/studio.py info  rock                       # controls, seeds, size range
python studio/studio.py build rock cuts=80 size=7        # numbers only (about 1 s)
python studio/studio.py shot  rock cuts=80 --views hero,top --size 256
python studio/studio.py stl   rock cuts=80 -o /tmp/ring.stl   # production STL
python studio/studio.py stop                             # stop the private server
```

`build` prints JSON: weight (silver, 14k, 18k), `min_wall_mm`, `band_width_mm`,
`inner_diameter_mm`, `faces`, `mesh_bytes`, `volume_cm3`. `wall_ms` is the real
time of this call. The `ms` field is 0 when the result came from the cache.
`stl` prints the path, bytes and triangle count. Default path:
`studio/.cache/<design>_<code>.stl`.

## Ring syntax

`<design>[:<specimen code>] [control=0..100] [control_seed=N] [size=N]`

* Designs: `rock`, `desert`. Controls and seeds: run `info <design>`.
* Missing controls are 50, seeds 0, size 8.5.
* A specimen code sets everything at once: `rock:50-59-84-17-51/0.3.0.0.0/8.5`
  (controls, seeds, size). Extra `control=` words after it override.
* `+` starts the next ring: `shot rock cuts=20 + rock cuts=80`. A new design
  name also starts a new ring: `shot rock desert`.
* `build` and `stl` take the same words. `stl` uses the first ring only.

## Shots

One PNG per call: one row per ring, one column per view, labelled.
Files land in `studio/.cache/shots/MMDD_HHMMSS.png`, or where `-o` says.
The command prints the path and, per ring, weight, wall and width.

* `--size N` pixels per view (default 384). Use 256 to 384.
* `--views a,b,c` (default `hero,front,top,detail`).
* Views: `hero` (3/4 from above), `front`, `back`, `left`, `right`, `top`,
  `under`, `low` (3/4 from below), `rear`, `detail` (close, upper band),
  `macro` (closer), `crown` (close, from the front).
* Custom `x,y,z@dist` views exist in `shot.js` but the comma split in
  `--views` makes them unusable from the command line today.

Shots use the site's own `index.html` viewer, with its lighting and material.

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

## Settings

* `STUDIO_PORT` (default 8765): port of the private server.
* `STUDIO_PYTHON`: interpreter for the server. Default is `pypy3` if found,
  else the python running `studio.py`. Rock runs fastest on PyPy; desert and
  the rock cut worker use `python3` with numpy (and manifold3d for rock).

## Troubleshooting

* Read `studio/.cache/server.log`. It has the server start-up lines and one
  line per build (with timing).
* "server did not start": the log tail is printed. Usual cause: a syntax
  error in a generator, or a missing module (`pip install -r requirements.txt`).
* "ring did not finish": the page got an error from the build. Run `build`
  for the same ring to see the message.
* `FAILED 500` in `build`: the generator raised. The message is printed.
* Stuck or odd state: `python studio/studio.py stop`, then run again.
* Port in use: set `STUDIO_PORT`.
* Cache files live in `studio/.cache/` (ignored by git).

## Compare and bench

see `python studio/studio.py compare --help`
