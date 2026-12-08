# Splitting and delegating bigger jobs

For jobs bigger than one seed change: a new seed, a feature across a generator and the site, an
audit of all seeds. The seed design loop and the team table are in [`docs/workflow.md`](docs/workflow.md).
This is advice, not a script. Say which shape you picked and why.
**Usage efficiency matters to the owner.** Every agent costs tokens. Your own written output is the
biggest cost, so hand writing-heavy work (docs, boilerplate, long files from a clear spec) to helpers.

## Delegation is expected
This file is the owner's standing go-ahead to delegate without asking each time.
* **Delegate:** independent research, sweeps across many files where you need only the conclusion,
  parallel parts of a build, a second-opinion review of tricky generator or site code.
* **Do it yourself:** a lookup of a few calls, a single-file edit, the fast seed loop, anything that
  needs decisions already in your context.
* **Depth:** nesting is 3 levels, 2 is usually enough. Use the third only for a real fan-out.
* After you delegate, do not run the same thing yourself. Wait. For a follow-up use `SendMessage`.
* Workflow scripts only when the owner asks ("use a workflow").

## Briefing
* Brief like a peer: the goal, what is decided or ruled out, exact paths (`seeds/<name>/SEED.md`,
  `LOOK.md`, `NOTES.md`, ring codes), and the scope it must stay in.
* Ask for a short structured result, e.g. "under 150 words: findings, file:line, open questions".
* Tell research agents not to edit. Tell builders which files they own.

## Models
Step up when a cheaper choice struggles.
| Job | Model |
|---|---|
| Finding code, listing files, looking at sheets (`Explore`, `render-tech`) | haiku |
| Routine implementation, checks, docs from a clear spec (`seed-rock`, `seed-desert`, `optimizer`, `tech-review`, `site-review`) | sonnet |
| Design calls, tricky review, planning (`design-lead`, `technical-lead`) | opus |

Choose model and effort when a session starts. Changing them mid-session clears the prompt cache.

## Shapes
**A. One session plus helpers.** One seed change, a bug, one layer. Cheapest. Start here.

**B. Phases in one session.** Layers depend on each other (new control, then `map_controls()`, then
`META` in `index.html`): do them in order, commit each step, `/compact` between.

**C. Read-only fan-out.** Compare seeds, audit controls, survey code. Parallel `Explore` or sonnet
helpers. Only summaries come back.

**D. Parallel sessions (option).** Only when parts truly do not touch the same files. Cut by owner:
one seed's generator and its notes / the site files (`index.html`, `server.py`, `design_worker.py`)
/ studio tooling (`studio/`). Agree contracts first: control names and ranges, the `META` mapping,
studio commands. Use `git worktree add .claude/worktrees/<name> -b <topic>/<name>`. Merge one branch
at a time, then run `python studio/studio.py check --quick`.

## Habits that save usage
* Read `SEED.md`, `LOOK.md` and the top of `NOTES.md` first. Do not re-explore what they say.
* Use `studio.py check` and `review` (no model) before asking a reviewer to look.
* Call reviews when a design is nearly done, not at every step.
* If an approach is failing, stop and tell the owner. Retrying is costly.
