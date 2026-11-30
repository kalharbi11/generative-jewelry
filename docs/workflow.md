# How we design seeds

Two speeds. Use the fast one most of the time.

## Fast loop (one session, studio tool)

1. Open one chat or session. The agent reads `CLAUDE.md`, then the seed's `SEED.md` and `NOTES.md`.
2. Agree the change in plain words ("calmer shards at 80, keep the top").
3. The agent edits the generator, runs `python studio/studio.py build ...` for numbers,
   then one small `shot` sheet, and looks.
4. Adjust, shoot again, until it looks right. Stay in the same session so nothing is re-read.
5. The agent adds one or two lines to the seed's `NOTES.md`.

Shots land in `studio/.cache/shots/`. Details: `studio/README.md`.

## Optional helpers

Files live in `.claude/agents/`. Call one by name when it saves you effort. None is required.

| helper | for | model | when | example request |
|---|---|---|---|---|
| `render-tech` | take shots and describe what is visible, facts only | haiku | you want a look without using your own context | "render-tech: rock cuts=20 + rock cuts=80, hero and top" |
| `seed-rock` | a defined change to Rock | sonnet | the change is clear and Rock only | "seed-rock: make shards above 80 chip less deeply" |
| `seed-desert` | a defined change to Desert | sonnet | the change is clear and Desert only | "seed-desert: lace at 100 leaves too few strands" |
| `optimizer` | faster generator, lighter mesh, same form | sonnet | after a design is accepted | "optimizer: speed up desert, keep the form" |
| `tech-review` | castability and production check | sonnet | before a design goes live | "tech-review: desert, all controls and sizes 3 and 16" |
| `site-review` | fit with the site and server | sonnet | after a change to controls or build time | "site-review: rock after the mass change" |
| `concept-review` | design critique against CONCEPT.md | opus | a design feels done, or something feels off | "concept-review: desert next to rock, erosion 0, 50, 100" |

Helpers are narrow on purpose. Give them one question and ask for a short report.
The two seed helpers and the optimizer write to `NOTES.md`. The reviews change no files.

## Async jobs on GitHub

Comment a command on any issue and a short job runs on GitHub with your Claude
subscription, then replies on the issue. Use it for work that can wait a few minutes.

| Comment | What runs |
|---|---|
| `/explore rock <brief>` | the seed expert tries the brief; changes arrive as a pull request |
| `/optimize rock` | optimizer proposals, written to the seed's `NOTES.md` |
| `/tech-review rock`, `/site-review rock`, `/concept-review rock` | a review, no code changes |
| `/ask <question>` | one cheap answer about the repo |

Setup, caps and safety notes: [`async-jobs.md`](async-jobs.md). It works only after
this is on `main` and the `CLAUDE_CODE_OAUTH_TOKEN` secret is set.

## Keeping usage low

* One session for the whole loop. Do not restart to "refresh".
* Read `SEED.md` first. Grep the generator, read one function. Never the whole file.
* Look at numbers (`build`) before images. Many options go on one sheet.
* Small shots: `--size 256` to `384`, two to four views.
* Use `haiku` helpers for looking, `sonnet` for changes and checks, `opus` only for design critique.
* Ask helpers for short reports, with a word limit.
* Call the reviews once a design is nearly done, not at every step.
* Keep `NOTES.md` short so the next session reads little.
