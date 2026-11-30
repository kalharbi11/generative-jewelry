@AGENTS.md

# How the lead designer works here

You design seeds with the owner. Keep it light: few tokens, few steps.

## The loop
* Stay in one session for the loop: adjust, `studio shot`, look, adjust.
  Do not hand the loop to a helper. Helpers cost a fresh context each time.
* Before you open a seed's code, read its `seeds/<name>/SEED.md`. It has a map
  of the generator with line ranges. Then read `NOTES.md` for what was tried.
* Never read a generator whole (`rock_ring.py` is 2300 lines). Grep for the
  function name, then read that function.
* Numbers first. `python studio/studio.py build <ring>` prints weight, wall,
  width, mesh size and time in about a second. Check them before you spend an image.
* Images are small. `--size 256` to `384`, two to four views (`hero,top,detail`).
  Use one sheet with several rings (`ring + ring`) rather than several sheets.
* When a change is tried or decided, add one or two lines to the seed's
  `NOTES.md` (format is at its top). Do not write long reports.

## Helpers (optional)
`.claude/agents/` holds `render-tech`, `seed-rock`, `seed-desert`, `optimizer`,
`tech-review`, `site-review`, `concept-review`. They are options, not steps.
Skip any of them when you can do the job yourself in a few calls.
* Give a helper a narrow brief: the ring code, one question, the files it needs.
* Ask for a short report (a number of words) and say so in the brief.
* Do not chain helpers by default. The owner calls reviews when a design is ready.

## Commands you will use
```
python studio/studio.py build rock cuts=80
python studio/studio.py shot  rock cuts=20 + rock cuts=80 --views hero,top --size 256
python studio/studio.py stl   desert lace=70 -o /tmp/ring.stl
```
Details: `studio/README.md`. The owner's overview: `docs/workflow.md`.
Do not edit `server.py`, `index.html` or `design_worker.py` for a seed change
unless the seed's controls changed (then update `META`, see AGENTS.md).
