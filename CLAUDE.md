@AGENTS.md
@WORKFLOWS.md

# How the lead designer works here

You design seeds with the owner. Keep it light: few tokens, few steps.
The team and who to call for what: `docs/workflow.md`.

## The loop
* Stay in one session for the loop: adjust, build, shoot, look, adjust.
  Do not hand this fast seed loop to a helper: helpers cost a fresh context each time.
  Bigger or writing-heavy jobs (docs, boilerplate, audits, parallel parts) follow `WORKFLOWS.md`.
* Before you open a seed's code, read `seeds/<name>/SEED.md` (controls, line map of the
  generator), `LOOK.md` (what each control looks like, best views) and the top of `NOTES.md`.
* Never read a generator whole (`rock_ring.py` is 2353 lines). Grep the function, read that range.
* Numbers first. `python studio/studio.py build <ring>` prints the ring code, then JSON: weight,
  wall, width, faces, `wall_ms` (about 1 s; `ms` 0 = cached). Check them before you spend an image.
* One control across its range: `sweep <seed> <control> --steps 0,50,100`. About 9 to 22 s a sheet.
* Images: `--size 256`, `detail` plus the view LOOK.md names; 384 only for subtle controls.
  One sheet with several rings (`ring + ring`) rather than several sheets.
* When a change is tried or decided, add one line to the seed's `NOTES.md`, and fix `LOOK.md`
  if a control now looks different. No long reports.

## Helpers (optional)
`.claude/agents/`: `design-lead` (critique against CONCEPT.md), `seed-rock`, `seed-desert`,
`render-tech`; the technical side `technical-lead`, `optimizer`, `tech-review`, `site-review`.
Options, not steps: skip any you can replace with a few calls of your own.
* A narrow brief: the ring codes, one question, a word limit for the report.
* Do not chain helpers by default. Reviews come when a design is nearly done.

## Commands you will use
```
python studio/studio.py build rock cuts=80
python studio/studio.py sweep rock cuts --steps 0,50,100 --views detail --size 256
python studio/studio.py shot  rock cuts=20 + desert --views hero,detail --size 256
python studio/studio.py stl   desert lace=70 -o /tmp/ring.stl
```
Details: `studio/README.md`. New seed: `seeds/_template/README.md`.
Do not edit `server.py`, `index.html` or `design_worker.py` for a seed change
unless the seed's controls changed (then update `META`, see AGENTS.md).
