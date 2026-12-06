# Async jobs (optional)

Comment a slash command on any issue in this repo. A short job runs on a GitHub-hosted runner and replies on the
issue. `/check` is scripted and uses no model; the others run `claude -p` with your Claude subscription. Use it for
work that does not need a fast loop. One workflow (`.github/workflows/agent.yml`), one helper
(`tools/agent_job.py`), no labels, no board.

**Status: not run on GitHub yet.** The first run should be `/check rock` (no secret needed), then a plain `/ask`.

## One-time setup
1. On your computer run `claude setup-token` and copy the token it prints.
2. Repo Settings, Secrets and variables, Actions: add a repository secret named `CLAUDE_CODE_OAUTH_TOKEN`.
3. Repo Settings, Actions, General, Workflow permissions: tick "Allow GitHub Actions to create and approve pull requests".

## Commands
Text after the command is the brief. An optional `haiku`, `sonnet` or `opus` right after the command (or after the seed) picks the model.

| Command | What it does | Example |
|---|---|---|
| `/check <seed> [ring]` | Scripted review (`studio.py review`), no model, no secret. Replies with the summary table; report and sheets in the artifact. | `/check desert lace=80` |
| `/review <seed> [ring] [model]` | The same scripted review, then ONE model pass (sonnet, $3 cap) reads the report and sheets and writes the final report: technical and castability, site and server fit, concept and look, and a verdict. | `/review rock 50-59-84-17-51/0.3.0.0.0/8.5` |
| `/explore <seed> <brief>` | Design exploration by that seed's expert. May edit the seed's generator. | `/explore rock try deeper cuts near the shank` |
| `/optimize <seed>` | Optimizer. Proposals only, written to the seed's `NOTES.md`. | `/optimize desert` |
| `/tech-review <seed>` | Technical review. No code edits. | `/tech-review rock` |
| `/site-review <seed>` | Review of how the seed shows on the site. No code edits. | `/site-review rock` |
| `/concept-review <seed>` | Critique by the design lead (`design-lead`) against CONCEPT.md and LOOK.md. No code edits. | `/concept-review desert opus` |
| `/ask <question>` | One cheap direct answer about the repo. | `/ask what does cut_worker.py do?` |

`[ring]` is a specimen code (`50-59-84-17-51/0.3.0.0.0/8.5`, or `rock:...`) and/or `control=value` words; default
all 50. Nothing else is accepted after the seed (the words become command arguments).

A bad command gets a usage reply on the issue. Each command uses the role file in `.claude/agents/` (`seed-<seed>`,
`optimizer`, `tech-review`, `site-review`, `design-lead` for `/concept-review`); `/ask` and `/check` have none.
`/review` inlines three of them (`tech-review`, `site-review`, `design-lead`) in one prompt: one job with one
shared, cached context is much cheaper than three separate reviews.

## By hand, without an issue
Actions tab, "Agent job", "Run workflow": seed, ring, and "with model". Off runs `/check`, on runs `/review`.
The reply goes to the run's summary page; the report and sheets are in the run's artifact.
Only the repo owner can start it this way.

## The review pipeline
1. Scripted, zero tokens: `python studio/studio.py review <ring> -o agent-out/review` builds the ring, the
   castability rings (extremes, sizes 3 and 16), a view sheet, one sweep sheet per control, site sync, timing,
   a production export and its watertight check. Each section gets PASS / WARN / FAIL by rule
   (thresholds: `LIMITS` in `studio/review.py`). `/check` stops here and posts the summary table.
2. `/review` only: one capped `claude -p` job gets the finished `report.md` and sheet names, is told not to
   re-run builds unless a number looks wrong, and writes the final report.
The same layer 1 runs locally: `python studio/studio.py review rock cuts=80`.

## Where results appear
- The runner reacts with 👀 on your comment right away.
- A reply comment on the same issue: under 300 words, the exact studio commands used, plus links to the run, the
  artifact (screenshot sheets and other files in `agent-out/`; issue comments cannot embed them) and the usage line.
- `/explore` and `/optimize`: if files changed, they go to branch `agent/<issue>-<command>` with a pull request. Never main.
- Failures get a short comment with the run link.

## Wait and caps
Expect a few minutes before anything happens (runner start, installs of Python packages, npm, Playwright, Claude Code).

| Command | Turns (told to the agent) | Budget |
|---|---|---|
| check | no model | $0 |
| review | 25 | $3 |
| ask | 15 | $1 |
| reviews | 40 | $4 |
| optimize | 60 | $6 |
| explore | 80 | $8 |

The budget is a hard `--max-budget-usd` cap. The Claude CLI here has no turn-limit flag, so turns are stated in the
prompt only. The job also stops after 45 minutes. Runs on one issue queue up, one at a time. Edit the table at the top of `tools/agent_job.py`.

## Safety
- The repo is public. Only comments by the repo owner (`author_association == 'OWNER'`) start a job; for everyone else the job is skipped before any secret is used.
- Pushes to main auto-deploy to the live server, so the job only pushes `agent/*` branches and opens PRs. You merge.
- Two jobs. `run` (read-only repo token, checkout without credentials) does the installs, the scripted review and
  the model step, then writes the changes as a patch. After the model step no step there uses any token.
  `publish` runs on a fresh runner, never runs repository code, applies the patch, pushes the branch, opens the
  PR and posts the reply. So nothing the model does can reach a token that can write to the repo.
- The patch may not change `.github/`, `tools/`, `setup.sh`, `deploy/` or `.git` (dropped or refused in `publish`),
  and the model is told never to touch secrets.
- The Claude token is only visible to the one step that runs `claude`. `/check` never uses it.
- It spends your subscription usage. Do not paste secrets in issues: the issue text goes into the prompt.
