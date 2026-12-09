# Generative Jewelry

A made-to-order jewelry studio built around **seeds**: each seed is a ring
design written as a program. A visitor shapes their own version with five
parameters, re-rolls variations, picks a size, and orders. The exact settings
(the *specimen code* plus the size) are the complete recipe for the ring: the
studio regenerates the same geometry at production resolution as an STL, which
is 3D printed, lost-wax cast in silver and finished by hand.

The same repository also hosts **Rock Field**, a separate volumetric relief
generator for CNC-cut foam panels (a class project), served under `/rockfield/`.

To build a seed, compare it with a baseline and take screenshots, see
[`studio/README.md`](studio/README.md).

> **GitHub is the source of truth.** The live server copies this repository and
> runs it. Nothing on any laptop is used. Settings that are secret or
> machine-specific live only on the server and are listed in
> [What lives outside the repository](#what-lives-outside-the-repository).
> For the concept, visual language and design thinking, see
> [`CONCEPT.md`](CONCEPT.md). AI agents: start with [`AGENTS.md`](AGENTS.md).

---

## Contents

1. [How it fits together](#how-it-fits-together)
2. [Repository map](#repository-map)
3. [The designs](#the-designs)
4. [The web page](#the-web-page)
5. [HTTP API](#http-api)
6. [Run it on your own computer](#run-it-on-your-own-computer)
7. [Production server](#production-server)
8. [What lives outside the repository](#what-lives-outside-the-repository)
9. [Deploying changes](#deploying-changes)
10. [Rebuild the server from scratch](#rebuild-the-server-from-scratch)
11. [Operations and troubleshooting](#operations-and-troubleshooting)
12. [Adding a new design](#adding-a-new-design)
13. [Open items and placeholders](#open-items-and-placeholders)
14. [Versions](#versions)

---

## How it fits together

```
 visitor's browser (index.html + three.js, renders the ring on their GPU)
        │  HTTPS
        ▼
 Cloudflare quick tunnel  ──  https://<random>.trycloudflare.com
        │  (outbound-only connection from the server; no open ports)
        ▼
 Vultr server  /opt/ring   (a git clone of this repository)
 ┌───────────────────────────────────────────────────────────────────┐
 │ server.py   on PyPy, 127.0.0.1:8000        systemd service "ring" │
 │   ├─ rock_ring.py       runs inside the server (pure Python, fast) │
 │   ├─ desert_ring.py     runs in a helper: design_worker.py         │
 │   │                     on system python3 + numpy                  │
 │   └─ /rockfield/...  →  rockfield_server.py on python3 + numpy,    │
 │                         127.0.0.1:8010 (rock_field.py, cnc_relief) │
 └───────────────────────────────────────────────────────────────────┘
```

* **Why PyPy plus python3?** `rock_ring.py` is pure Python and runs about 3–5×
  faster on PyPy (about 0.2–0.4 s per slider move). `desert_ring.py` and the rock
  field need **numpy**, which PyPy 3.12 does not have, so they run in separate
  processes on the system `python3`. `server.py` starts and restarts those
  helpers by itself.
* **One request at a time.** Builds are serialized by a lock; while one visitor's
  ring is solving, the next waits. The page only sends the newest settings.
* **The geometry travels, not pictures.** The server sends the mesh; the
  browser draws it. Upgrading the look of the viewer does not touch the server.

## Repository map

Files that the live server starts by name (`server.py`, `design_worker.py`, `index.html`) stay in the top
folder. Ring seeds live in `seeds/<name>/`, other apps in `projects/<name>/`. File names use **underscores**. A space in a
name (`rock ring.py`) breaks imports. Some upload tools replace underscores
with spaces, so check after uploading.

| File | What it is | Runs on | Needs |
|---|---|---|---|
| `server.py` | The web server: page, `/params`, `/generate`, `/export`, STL lock, starts the helpers, proxies `/rockfield/` | PyPy (or any Python 3) | stdlib |
| `seeds/rock/rock_ring.py` | Design 01 **Rock**: engine + website layer (`map_controls`, `build_ring`). Also works as a Grasshopper (Rhino 8) Python component | in `server.py` | stdlib (Rhino modules only inside Grasshopper) |
| `seeds/desert/desert_ring.py` | Design 02 **Desert**: voxel engine (surface nets) + website layer | `design_worker.py` | numpy |
| `design_worker.py` | Runs a numpy design for the PyPy server over stdin/stdout. Started automatically | python3 | numpy |
| `seeds/rock/cut_worker.py` | Subtracts Rock's chisel cuts as 3D booleans for the PyPy server. Started automatically | python3 (venv) | numpy, manifold3d |
| `index.html` | The ring configurator page (seed tabs, five controls each, size, order) | browser | three.js 0.170.0 + Google Fonts from CDNs |
| `projects/rock_field/rock_field.py` | **Rock Field** engine: volumetric erosion relief for a foam panel (inches). Also a Grasshopper component | `projects/rock_field/rockfield_server.py` | numpy (scipy optional) |
| `projects/rock_field/cnc_relief.py` | Makes a Rock Field design machinable on a 3-axis router (height map, bit roll, STL/PNG/DXF) | python3 | numpy |
| `projects/rock_field/rockfield_server.py` | Rock Field web server (port 8010), started by `server.py` | python3 | numpy |
| `projects/rock_field/rockfield.html` | Rock Field page (all `rock_field.PARAMS` as sliders) | browser | three.js 0.170.0 |
| `setup.sh` | One-time (re-runnable) server setup: swap, user, PyPy, numpy, secrets file, services, tunnel, firewall, helper commands, deploy-on-push key | Ubuntu as root | apt, internet |
| `server_audit.sh` | Read-only check of a running server: drift from GitHub, services, keys present (no secret values printed) | Ubuntu as root | — |
| `bench.py` | Speed test for `seeds/rock/rock_ring.py` | any Python | — |
| `requirements.txt` | Python packages (numpy, manifold3d). On the server `setup.sh` installs it into `/opt/ring-venv` | — | — |
| `studio/` | Local build, compare and screenshot tool for seeds. See `studio/README.md` | python3 + node | numpy, manifold3d |
| `archive/` | old versions of engines kept for reference (e.g. `rock_ring_v1.2_2026-10-28.py`). Not imported by anything | — | — |
| `ring.env.example` | Template of `/etc/ring.env` (the real one holds the secret key and is never committed) | — | — |
| `.github/workflows/deploy.yml` | GitHub Action: on every push to `main` it logs in to the server and runs `ring-update`. See [Deploying changes](#deploying-changes) | GitHub | repo secrets `VPS_SSH_KEY`, `VPS_HOST` |
| `deploy/github_action.pub` | public half of the Action's key; `setup.sh` installs it so it can **only** run `ring-update` | — | — |
| `CONCEPT.md` | Concept, visual language, design thinking | — | — |
| `AGENTS.md` | Short rules and entry points for AI agents | — | — |

## The designs

Every customer control runs **0–100**. **50 is the studio look.** 0 and 100
only push calmer or bolder from there, inside ranges that stay castable. Each
control has its own **seed** (an integer, default 0); *regenerate* sends
`seed + 1` and re-rolls only that control's layer, so everything else stays.

### 01 Rock (`rock_ring.py`, `website_ring 1.6`)

A band shaped like a river stone: an organic, rocky mass with chisel cuts and
chipped facets, heavy on top and calm underneath.

| Control | 0 → 100 | Engine (see the docstring and `map_controls`) |
|---|---|---|
| form | calmer → bolder rock | `form_intensity` 0.65 → 1.35 |
| cuts | few → many chisel cuts | `cut_count` 5 → 20 |
| flow | sits straight → wanders and leans | sway 0.15 → 0.9 mm, roll 4 → 14° |
| mass | 0–50: slimmer → heavier, lumpier · 50–70: the top squares off · above 70: holds | 0–50: top wall 2.9 → 3.7 mm, top width 4.2 → 5.2 mm · 50–70: `top_square` 0 → 1 (shoulders fill toward a flatter, boxier top; sides, lumps and swell thin slightly). About 7.3 g at 50 → 9.7 g at 70+ (US 8.5) |
| shards | few soft chips → many crisp chips | chip depth, coverage, size |

Mesh: the soft rock body is a fixed `nt × M` quad grid built on PyPy. The
**chisel cuts are real 3D booleans** (`CUT_MODE = "boolean"`): the engine
describes each cut as a convex wedge of planes, and `cut_worker.py` (system /
venv Python + `manifold3d`) subtracts them, after removing the protected core
from them. Cut faces are refined (~0.3 mm), their edges get a slight round-over
and a faint chisel waviness (`EDGE_SOFT`, `WAVE_MM`), and cut floors stay
`CUT_FLOOR_MARGIN` above the core. Cuts near a band edge run out through it;
near pairs get a bridge cut. If the helper can't start, Rock falls back to the
old grid cuts (`CUT_MODE = "grid"`). The page then gets an indexed triangle mesh
(`int32 -3, nv, nt`). Quality `0 / 1 / 2` = 0.32 / 0.20 / 0.08 mm (live uses 0;
2 = production STL). Safety floors: wall never below 1.8–1.9 mm, bore exact.

### 02 Desert (`desert_ring.py`, `desert_ring 0.2`)

Wind and sand: only dunes. One sand surface wrapped round the finger, heavy at
the top and quiet at the bottom, with no built-in direction.

| Control | 0 → 100 |
|---|---|
| scale | fine sand texture (1.5 mm) → one big dune is the form (18 mm) |
| height | shallow → deep relief (10 → 36 % of the dune size) |
| crest | round soft swells → knife crests over broad flats |
| swell | even band → big rolling landform the dunes ride on |
| melt | crisp → softened, smooth flowing skin |

Each control has a seed. A 3D field on a cylindrical voxel grid (ridged fbm
noise as a displacement over a superellipse dome) → surface nets → indexed quad
mesh. Voxel size `0 / 1 / 2` = 0.17 / 0.13 / 0.08 mm. **Lost-wax rules built
in:** protected core band, metal thinner than 0.55 mm removed, air gaps
narrower than 0.45 mm closed, sealed voids filled, floating pieces removed, light weight
governor (8 g silver cap at US 8.5, outward relief only).
About 0.75 s per change at US 8.5; a production export takes about 6.5 s.

### Ring size (both rings)

US 3–16 in quarter steps; inner diameter = `11.63 + 0.8128 × size` mm. Walls and
widths follow 60 % of the diameter change; features follow it fully; the
castability floors never shrink.

### Rock Field (`rock_field.py` + `cnc_relief.py`, `rock_field 0.4`)

A volumetric erosion relief for a foam panel (units: **inches**). Parameter
groups: STOCK, TERRAIN, MACRO, BOTTOM, ZONES, STRATA, FLUTES, CAVES, HONEYCOMB,
MELT, OUTPUT (all listed in `rock_field.PARAMS`, shown as sliders by
`rockfield.html`). `cnc_relief.py` turns a design into what a ball-nose or flat
bit can actually cut (removes undercuts, fills pits narrower than the bit,
optional holder and ridge limits) and writes STL, 16-bit PNG height map,
leftover map, report and outline DXF/SVG. On the server the voxel count is
capped (`FIELD_MAX_VOXELS` 1.5 M live, `FIELD_MAX_EXPORT_VOXELS` 4 M export).

## The web page

`index.html` is one self-contained file (no build step). Key parts of its script:

* `API` (empty = same server), `CONFIG` (placeholder pricing: `base + perGram ×
  silver grams`, lead time, `checkoutUrl`), `DESIGNS` (tab names and copy),
  `META` (labels, end words and the live readout text for every control).
* `META` **mirrors `map_controls()`** in the ring scripts so the readout
  (“14 chisel cuts”, “Wall 3.3 mm”) updates instantly while dragging. If you
  change a mapping in Python, change the number there too.
* The current ring is kept in the URL: `#r=50-59-84-17-51/0.3.0.0.0/8.5`
  (Rock) or `#desert/r=…`. That string is the **specimen code** (values / seeds /
  size) and reproduces the ring exactly.
* `?studio=<EXPORT_KEY>` shows a *Download STL* button (production export).
* Layouts: desktop (console strip under the viewer), tablet, portrait phone
  (everything on one screen) and landscape phone (ring left, controls right).

## HTTP API

| Method / path | Body | Returns |
|---|---|---|
| `GET /` | | `index.html` (read from disk on every request) |
| `GET /params?design=rock\|desert` | | controls, seeds, size range, version, list of designs and whether each is available |
| `POST /generate` | `{"client": "...", "design": "rock", "params": {"form": 50, "cuts_seed": 2, "ring_size": 8.5}}` | binary mesh + header `X-Info` (url-encoded JSON: weight, min wall, band width, timings). Rock = grid layout, Desert = indexed (`int32 -2, nv, nq`, then vertices and quads). `204` = a newer request from the same browser replaced this one |
| `POST /export` | same body; header `X-Export-Key` | binary STL (mm); a copy plus its info JSON is saved in `exports/`. `403` without the right key when `EXPORT_KEY` is set |
| `GET /health` | | `ok` |
| `/rockfield/...` | | passed through to `rockfield_server.py` (`/`, `/params`, `/progress`, `/generate`, `/export`; export also needs the key) |

## Run it on your own computer

```bash
pip install -r requirements.txt     # numpy, only for Desert and Rock Field
python server.py                    # or: pypy server.py (faster Rock)
# open http://localhost:8000      and http://localhost:8010 for Rock Field alone
```

* With no `EXPORT_KEY` set, STL export is open (fine locally): open
  `http://localhost:8000/?studio` to see the button.
* Running `server.py` with PyPy: Desert and Rock Field use `python3` from your
  PATH (override with `DESIGN_PYTHON=/path/to/python`); that Python needs numpy.
* Each engine also runs alone, e.g.
  `python seeds/desert/desert_ring.py scale=60 crest=80 --stl out.stl`.

## Production server

| | |
|---|---|
| Provider / plan | Vultr Cloud Compute, Shared CPU, **High Performance AMD, 1 vCPU, 1 GB RAM, 25 GB NVMe** (about $6/month, billed hourly) |
| Location / OS | New Jersey; **Ubuntu 26.04 LTS x64** |
| Address | see the Vultr dashboard (server label `ring`). Log in as `root`, password in the dashboard, or use **View Console** in the browser |
| Public URL | Cloudflare **quick tunnel**: random `https://<words>.trycloudflare.com`. **Changes when the server reboots or the tunnel restarts.** Run `ring-url` to see it |
| Backups | Vultr automatic backups are **off**. The code is safe in GitHub; `exports/` and `/etc/ring.env` are not backed up anywhere (see below) |

Memory: the PyPy server uses about 350–650 MB, the Desert helper about 170 MB,
a Desert export about 840 MB briefly; a 2 GB swap file absorbs the peaks. If
exports become regular, resize to the 2 GB plan (no setup changes needed).

## What lives outside the repository

Everything below is **created by `setup.sh`** unless marked *manual*. Nothing
here should be committed. Run `sh /opt/ring/server_audit.sh` to see the
current state (prints no secret values).

| Path on the server | Contains | Created by | Secret? |
|---|---|---|---|
| `/opt/ring/` | git clone of this repo (the running code) | *manual* `git clone` | no |
| `/opt/ring/exports/` | every STL exported + its settings JSON (`exports/rockfield/` for Rock Field). **The only copies.** | the server | no, but valuable |
| `/etc/ring.env` | `EXPORT_KEY` (studio key), `PORT`, `DESIGN_PYTHON` (set by `setup.sh` to the venv); optional `FIELD`, `FIELD_PORT`, `FIELD_MAX_VOXELS`, `FIELD_MAX_EXPORT_VOXELS`, `DESIGN_PYTHON`, `HOST`. Template: `ring.env.example` | `setup.sh` (random key) | **yes** |
| `/root/.ssh/ring_deploy` (+ `.pub`) | read-only **deploy key**; its `.pub` is registered in GitHub → repo Settings → Deploy keys | *manual*, see rebuild step 3 | **yes** (private key) |
| `/root/.ssh/known_hosts` | GitHub's host key | *manual* (`ssh-keyscan`) | no |
| `/root/.ssh/authorized_keys` | keys allowed to log in. Includes the GitHub Action's key (`deploy/github_action.pub`) restricted to `command="/usr/local/bin/ring-update"` | `setup.sh` (Action key) / Vultr | no (public keys) |
| `/opt/pypy/` | PyPy 3.12 v8.0.1 | `setup.sh` | no |
| `/opt/ring-venv/` | Python venv for the numpy helpers (sees the apt numpy, adds `requirements.txt` such as manifold3d); `DESIGN_PYTHON` in `/etc/ring.env` points at it | `setup.sh` | no |
| `/usr/local/bin/ring-python` | symlink to the interpreter that runs `server.py` (PyPy) | `setup.sh` | no |
| `/usr/local/bin/ring-url`, `ring-update`, `ring-logs` | helper commands | `setup.sh` | no |
| `/etc/systemd/system/ring.service` | runs `ring-python -u server.py` as user `ring` in `/opt/ring` | `setup.sh` | no |
| `/etc/systemd/system/ring-tunnel.service` | `cloudflared tunnel --url http://127.0.0.1:8000` | `setup.sh` | no |
| `/etc/systemd/system/ring-slides-tunnel.service` | second quick tunnel, `--http-host-header slides.ring`: its bare address opens the slides deck (`ring-url slides`) | `setup.sh` | no |
| `/swapfile` (+ `/etc/fstab` line) | 2 GB swap | `setup.sh` | no |
| ufw firewall | incoming SSH only | `setup.sh` | no |
| apt packages | `python3-numpy`, `python3-venv`, `git`, `ufw`, `curl`, `bzip2`, `cloudflared` (.deb from GitHub) | `setup.sh` | no |
| system user `ring` | runs the server, owns `exports/` | `setup.sh` | no |

**Outside the server:**

| Where | What |
|---|---|
| GitHub repo → Settings → **Deploy keys** | the server's read-only key (`ring_deploy.pub`) |
| GitHub repo → Settings → **Secrets and variables → Actions** | `VPS_HOST` (server IP) and `VPS_SSH_KEY` (private key matching `deploy/github_action.pub`; kept nowhere else) |
| Vultr account | the server itself, its root password, billing |
| Cloudflare | nothing yet (quick tunnels need no account). A named tunnel + domain would add a tunnel token on the server |

## Deploying changes

1. Commit to `main` on GitHub (web upload, the app, or `git push`).
2. The GitHub Action **Deploy to server** starts at once, logs in to the server
   and runs `ring-update`: pull, then restart the server for **any** change
   (HTML too). The site is live again a few seconds later. If `setup.sh` or
   `deploy/github_action.pub` changed, it re-runs `setup.sh` instead (which
   also restarts the server). Pushes are handled one at a time.
3. Check: GitHub → **Actions** (green tick = live; the log shows what changed),
   or refresh the site. To redeploy without a commit: Actions → Deploy to
   server → **Run workflow**. On the server, `ring-update` still works by hand.

How the login is locked down: the Action's key is in `/root/.ssh/authorized_keys`
as `restrict,command="/usr/local/bin/ring-update"`, so whatever the Action
asks for, the server only ever runs `ring-update` (no shell, no forwarding).
The Action log is public (the repository is public), so `ring-update` and the
update run of `setup.sh` never print the studio key.

**Replacing the Action key** (if `VPS_SSH_KEY` leaks or is lost): make a new
ed25519 key pair, commit the public half as `deploy/github_action.pub`, put the
private half in the `VPS_SSH_KEY` secret, then run `ring-update` once on the
server (the old key is removed, so the Action cannot install the new one itself).

## Rebuild the server from scratch

1. **Vultr → Deploy:** Shared CPU → High Performance (AMD) → `vhp-1c-1gb-amd`
   (or `-2gb-`), New Jersey, Ubuntu 26.04 LTS x64, automatic backups off,
   hostname/label `ring`. Note the IP and root password.
2. **Log in:** `ssh root@<IP>` (or Vultr **View Console**).
3. **Deploy key** (lets the server read the repo; needed if the repo is private,
   harmless if public):
   ```bash
   ssh-keygen -t ed25519 -N "" -f ~/.ssh/ring_deploy -C ring-server -q
   ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts 2>/dev/null
   cat ~/.ssh/ring_deploy.pub
   ```
   GitHub → repo → Settings → Deploy keys → Add → paste, **write access off**.
4. **Clone and set up:**
   ```bash
   apt-get install -y -qq git && GIT_SSH_COMMAND="ssh -i ~/.ssh/ring_deploy -o IdentitiesOnly=yes" \
     git clone git@github.com:kalharbi11/generative-jewelry.git /opt/ring && bash /opt/ring/setup.sh
   ```
   It ends by printing the public address and the studio link. **Save the studio
   key somewhere private** (a password manager). It is also in `/etc/ring.env`.
5. **Deploy on push:** GitHub → repo → Settings → Secrets and variables →
   Actions: set `VPS_HOST` to the new IP (`VPS_SSH_KEY` stays the same).
6. **Optional:** restore old `exports/` from your backup.

## Operations and troubleshooting

| Command (on the server) | Does |
|---|---|
| `ring-url` | current public address |
| `ring-update` | pull from GitHub now and restart (what the Action runs on every push) |
| `ring-logs` | live server log (Ctrl+C to leave) |
| `systemctl restart ring` | restart the site (address stays) |
| `systemctl restart ring-tunnel` | new tunnel → **new address** |
| `sh /opt/ring/server_audit.sh` | read-only health and drift report |
| `cd /opt/ring && ring-python bench.py` | Rock speed test |

| Symptom | Cause / fix |
|---|---|
| `ModuleNotFoundError: No module named 'rock_ring'` (or another module) | the file on GitHub has a space instead of `_`. Rename it on GitHub, then `ring-update` |
| Desert tab grey; log says `design 'desert' is off` | `python3-numpy` missing (`apt-get install -y python3-numpy`) or `design_worker.py` missing or misnamed; then `ring-update` or `systemctl restart ring` |
| Site address stopped working | the server rebooted or the tunnel restarted: run `ring-url`. A permanent address needs a Cloudflare named tunnel + domain |
| “The ring engine is offline” on the page | `systemctl status ring`, `ring-logs`; usually a Python error after an update |
| Slow or stuck during an export | memory: check `free -m`; consider the 2 GB plan |
| Action **Deploy to server** fails with `Permission denied` | `VPS_SSH_KEY` secret empty/wrong, or the key is not installed on the server: run `ring-update && bash /opt/ring/setup.sh` there once |
| Action fails with a timeout | `VPS_HOST` is wrong (new server IP?) or the server is off |
| `ring-update` says *not possible to fast-forward* | files were edited directly on the server. `cd /opt/ring && git status`; save anything needed, then `git reset --hard origin/main` |

## Adding a new design

A design (a **seed**) is a Python module in its own folder, `seeds/<name>/<name>_ring.py`, with the
same interface as `rock_ring.py`. `server.py` and `design_worker.py` add every `seeds/*/` folder
to `sys.path`, so a new folder needs no path edit:

```text
VERSION, CONTROLS (5 names), SEEDS (5 names), RING_SIZE (dict)
map_controls(**controls, ring_size, quality, **seeds) -> (engine_params, used_controls)
build_ring(cache=dict, **controls) -> (out, info)      # out None on error
  out: {"verts", "faces" (quads)} (+ "nt", "M" for the grid layout)
  info: {"weight_g": {"silver925": ...}, "min_wall_mm", "band_width_mm", ...}
stl_bytes(out) -> bytes        # needed for non-grid meshes
```

Then:
1. `server.py`: add it to `DESIGN_ORDER` / `DESIGN_LABEL`, and import it like
   `desert_ring` (module name = file name, no path) (numpy designs: same `try: import … except: WorkerDesign(…)`
   pattern, plus a `QUALITY` entry).
2. `index.html`: add a tab in `<nav class="seeds">`, an entry in `DESIGNS`
   (number, name, intro text) and in `META` (labels, end words, readouts that
   mirror its `map_controls`).
3. Keep castability rules inside the design (minimum wall, minimum feature,
   minimum gap). The website should never be able to produce a ring that
   cannot be cast.

## Open items and placeholders

* **Brand name** (“brand.” in the page), pricing formula, lead time and
  `checkoutUrl` are placeholders in `index.html` `CONFIG`.
* **Orders:** no checkout yet. Planned: an order stores the specimen code + size,
  and the studio exports the STL from it (`?studio=<key>`).
* **Permanent address:** Cloudflare named tunnel + own domain (steps in the
  comments of `setup.sh`).
* **Repository visibility:** the repository is currently **public**, so the
  engines and setup are readable by anyone. Decide whether it should be
  private. The deploy key setup already supports a private repo.
* **Backups of `exports/`** and of the studio key are not automated.
* No automated tests; `bench.py` and the smoke checks in `server_audit.sh` are
  the current checks.

## Versions

| Component | Version |
|---|---|
| PyPy (server) | 3.12 v8.0.1 (`setup.sh` falls back to 3.11 v8.0.1, then the distro, then CPython) |
| System Python / numpy (server) | Ubuntu 26.04 `python3` + `python3-numpy` 2.3.x (apt) |
| three.js | 0.170.0 (jsDelivr CDN, pinned in both HTML files) |
| Fonts | Inter 300/400/500, IBM Plex Mono 300/400/500 (Google Fonts) |
| cloudflared | latest release at setup time |
| Engines | `website_ring 1.6`, `desert_ring 0.2`, `rock_field 0.4`, `cnc_relief 0.3` |
