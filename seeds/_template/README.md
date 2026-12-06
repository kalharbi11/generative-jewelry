# Starting a new seed

Copy this folder's three `.md` files into `seeds/<name>/` and fill them in as you go.
Keep only Markdown here: `server.py` puts every `seeds/*/` folder on its import path.

1. **Folder and file.** `seeds/<name>/<name>_ring.py` (underscores, no spaces). No path edits:
   `server.py` and `design_worker.py` add every seed folder to `sys.path`.
2. **Interface** (README.md "Adding a new design"; `seeds/desert/desert_ring.py` is the shortest model):
   `VERSION`, `CONTROLS` (5 names), `SEEDS` (5 names, `<control>_seed`), `RING_SIZE` (dict),
   `map_controls(**controls, ring_size, quality, **seeds) -> (engine_params, used_controls)`,
   `build_ring(cache=dict, **controls) -> (out, info)`, `stl_bytes(out)` for non-grid meshes.
   `info` needs `weight_g`, `min_wall_mm`, `band_width_mm`.
   50 on every control and every seed 0 is the studio look. Castability rules live in the generator.
3. **Register in `server.py`:** add the name to `DESIGN_ORDER` and `DESIGN_LABEL`, and import it like
   `desert_ring` (numpy seeds: the same `try: import ... except: WorkerDesign(...)` pattern, plus a
   `QUALITY` entry). This is the technical lead's file: ask, or follow README.md exactly.
4. **Register in `index.html`:** the tab in `<nav class="seeds">` (replace a `03 —` placeholder),
   an entry in `DESIGNS` (no, name, lede) and in `META` (label, two end words, a readout that
   mirrors `map_controls`).
5. **First checks:**
   ```
   python studio/studio.py info  <name>          # lists it once server.py knows it
   python studio/studio.py build <name>          # numbers for the studio look
   python studio/studio.py sweep <name> <control> --steps 0,50,100 --views hero,detail --size 256
   ```
   One sweep per control. Write what you see into `LOOK.md`, the line map into `SEED.md`.
6. Add a seed expert: copy `.claude/agents/seed-desert.md` to `seed-<name>.md` and change the names
   and constraints. `/explore <name>` on GitHub then finds it by itself.
