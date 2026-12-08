# Notes for AI agents

Read [`README.md`](README.md) (technical) and [`CONCEPT.md`](CONCEPT.md)
(design intent) before changing anything. For one seed, read
`seeds/<name>/SEED.md` first. Workflow and helpers: `docs/workflow.md`.
Bigger jobs, delegation and model choice: [`WORKFLOWS.md`](WORKFLOWS.md). Follow it.

## Layout

* `seeds/rock/` : `rock_ring.py`, `cut_worker.py`, `SEED.md`, `NOTES.md`
* `seeds/desert/` : `desert_ring.py`, `SEED.md`, `NOTES.md`
* `projects/rock_field/` : the class project (not a seed)
* `server.py`, `index.html`, `design_worker.py` : the site, in the root
* `studio/` : local build and screenshot tools (`studio/README.md`)
* `.claude/agents/` : optional helpers
* slides/ : the presentation deck, served at /slides/. Independent of the rules here: see slides/CLAUDE.md

## Ground rules

* **GitHub `main` is the source of truth.** The server at `/opt/ring` is a git
  clone of it. Never edit files on the server directly. Change them in the repo
  and push: the GitHub Action runs `ring-update` on the server on every push.
* **Never commit secrets:** `/etc/ring.env` (holds `EXPORT_KEY`), private SSH
  keys, root passwords, tunnel tokens. Use `ring.env.example` for new settings.
  The repository is currently **public**.
* **File names use underscores** (`rock_ring.py`, `design_worker.py`). Upload
  tools have turned them into spaces before, which breaks the server. Check after
  every upload.
* **Keep `index.html` `META` in sync with `map_controls()`** in each ring script
  (the live readouts mirror the Python mappings).
* **Keep castability inside the generators** (minimum wall, feature, gap). The
  site must never produce a ring that cannot be lost-wax cast.
* **Keep the visual language** (CONCEPT.md §5–6): hairlines, square corners, no
  shadows or accent colours, Inter + IBM Plex Mono, the ring is the hero.
* **Do not** pip-install numpy into PyPy or repoint `/usr/local/bin/ring-python`.
  Rock runs on PyPy; numpy designs run on the system `python3` via helpers.
* Before deploy or server work, run `sh /opt/ring/server_audit.sh` and read its
  output. It prints no secret values.

## Server access (ask the owner)

Vultr server label `ring` (Ubuntu 26.04, user `root`). The IP and password are
in the owner's Vultr dashboard; the owner can also use **View Console** there.
Helper commands: `ring-url`, `ring-update`, `ring-logs`.

## Quick local check

```bash
pip install -r requirements.txt
python server.py      # http://localhost:8000  (Rock, Desert)  and /rockfield/
```

Studio check (no browser, no port 8000; first `shot` runs `npm install` in `studio/`):

```bash
python studio/studio.py build rock                      # numbers, about 1 s
python studio/studio.py shot rock desert --size 256     # one sheet in studio/.cache/shots/
```
