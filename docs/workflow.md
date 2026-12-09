# How we design seeds

Bigger or writing-heavy jobs, and how to split them: [`WORKFLOWS.md`](../WORKFLOWS.md).

## The team at a glance

```
owner
 └─ lead designer: the chat session you are in (Claude Code). Runs the fast loop itself.
     ├─ design lead      .claude/agents/design-lead.md     opus    form, concept, the seeds side by side
     │   ├─ seed-rock, seed-desert   (one per seed)         sonnet  one defined change to one seed
     │   └─ render-tech                                     haiku   sheets plus a factual description
     └─ technical lead   .claude/agents/technical-lead.md  speed, castability, site fit
         └─ optimizer, tech-review, site-review                     speed, castability, the site
```

Every helper is optional and can be called directly by whoever is leading. None is a required step.
In a session without the Agent tool, the lead designer does the job itself with the same commands.

## Who to call for what

| call | for | example request |
|---|---|---|
| nobody (do it yourself) | most loops: one change, one sheet | `python studio/studio.py sweep rock cuts --steps 0,50,100 --views detail --size 256` |
| `design-lead` | does it serve CONCEPT.md, does it sit well beside the other seeds | "design-lead: desert scale 0, 50, 100 next to rock at 50; is scale 100 still Dunes?" |
| `seed-rock` | a defined change to Rock | "seed-rock: shards above 80 chip less deeply; report under 120 words" |
| `seed-desert` | a defined change to Desert | "seed-desert: crests at crest 100 and scale 20 read as thin fins; soften them" |
| `render-tech` | a look without spending your own context on images | "render-tech: rock flow=0 + rock flow=100, views under,detail" |
| `technical-lead` | anything technical: speed, the site, production | "technical-lead: is desert scale 100 fast enough for the live site?" |
| `optimizer` | faster generator, lighter mesh, same form (after a design is accepted) | "optimizer: speed up desert, keep the form" |
| `tech-review` | castability and production check before going live | "tech-review: desert, all controls and sizes 3 and 16" |
| `site-review` | fit with the site and server after control or build-time changes | "site-review: rock after the mass change" |

## Checks that cost no tokens
* `python studio/studio.py check --quick` builds every seed at default and at extremes (about a
  minute) and fails on a build error or a wall under the floor. It also runs on every pull request.
* `python studio/studio.py review <ring>` writes a report folder in 2 to 3 minutes: numbers,
  extremes, a sweep sheet per control, timings, the page-readout check, and a pass/warn/fail table.
  Add `--before <stl or ring>` for a same-form verdict. Hand the report to a reviewer instead of
  letting the reviewer render.

## Fast loop (one session, studio tool)

1. The lead designer reads `CLAUDE.md`, then the seed's `SEED.md`, `LOOK.md` and the top of `NOTES.md`.
2. Agree the change in plain words ("calmer shards at 80, keep the top").
3. Edit the generator, `python studio/studio.py build ...` for numbers, then one small sheet, look.
4. Adjust, shoot again, until it looks right. Stay in the same session so nothing is re-read.
5. Add one line to the seed's `NOTES.md`; update `LOOK.md` if a control now looks different.

Shots land in `studio/.cache/shots/` (not committed). Details: `studio/README.md`.
New seed: `seeds/_template/README.md`.

## Async jobs on GitHub

Comment a command on any issue and a short job runs on GitHub with your Claude
subscription, then replies on the issue. Use it for work that can wait a few minutes.

| Comment | What runs |
|---|---|
| `/explore rock <brief>` | the seed expert tries the brief; changes arrive as a pull request |
| `/optimize rock` | optimizer proposals, written to the seed's `NOTES.md` |
| `/tech-review rock`, `/site-review rock` | a review, no code changes |
| `/concept-review rock` | a design critique by the design lead, no code changes |
| `/check rock [ring code]` | the scripted review only: no model, no tokens; posts the pass/warn/fail table |
| `/review rock [ring code]` | the scripted review, then one capped model pass; one final report with a verdict |
| `/ask <question>` | one cheap answer about the repo |

Setup, caps and safety notes: [`async-jobs.md`](async-jobs.md). It works only after
this is on `main` and the `CLAUDE_CODE_OAUTH_TOKEN` secret is set.

## Keeping usage low (measured 2026-11-30)

* Time, not image tokens, is the cost of a sheet. A 3-ring, 2-view sheet at 256 px is 512 x 834 px
  (about 600 image tokens) and takes 13 to 15 s for Rock, 13 to 22 s for Desert. One view, three rings: about 9 s.
  One ring, one view: about 4 s.
* `build` is about 1 s for Rock, 1.3 to 3.7 s for a cold Desert build. `ms` 0 means it came from the cache.
  `stl` takes about 11 s (Rock, 26 MB); `compare` about 30 s. Use them only when the form must be measured.
* `--size 256` with `detail` shows surface; `hero` and `top` at 256 show only the silhouette.
  Use 384 only for subtle controls (Desert ridge and melt).
* Pick views from the seed's `LOOK.md`: some controls are invisible from the top
  (Rock flow needs `under`, Desert swell needs `hero` or `front`).
* `sweep <seed> <control> --steps 0,50,100` answers "what does this control do" in one sheet.
* Read `SEED.md` and `LOOK.md` before any code. Grep the generator, read one function.
* Helpers: one question, ring codes, a word limit. Haiku for looking, Sonnet for changes and checks,
  Opus only for the design lead. Call reviews when a design is nearly done, not at every step.
* Keep `NOTES.md` to one line per decision so the next session reads little.
