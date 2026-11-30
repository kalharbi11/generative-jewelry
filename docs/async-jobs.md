# Async jobs (optional)

Comment a slash command on any issue in this repo. A short `claude -p` job runs on a GitHub-hosted runner, using your
Claude subscription, and replies on the issue. Use it for work that does not need a fast loop. One workflow
(`.github/workflows/agent.yml`), one helper (`tools/agent_job.py`), no labels, no board.

**Status: not run on GitHub yet.** The first run should be a plain `/ask` to check the setup.

## One-time setup
1. On your computer run `claude setup-token` and copy the token it prints.
2. Repo Settings, Secrets and variables, Actions: add a repository secret named `CLAUDE_CODE_OAUTH_TOKEN`.
3. Repo Settings, Actions, General, Workflow permissions: tick "Allow GitHub Actions to create and approve pull requests".

## Commands
Text after the command is the brief. An optional `haiku`, `sonnet` or `opus` right after the command (or after the seed) picks the model.

| Command | What it does | Example |
|---|---|---|
| `/explore <seed> <brief>` | Design exploration by that seed's expert. May edit the seed's generator. | `/explore rock try deeper cuts near the shank` |
| `/optimize <seed>` | Optimizer. Proposals only, written to the seed's `NOTES.md`. | `/optimize desert` |
| `/tech-review <seed>` | Technical review. No code edits. | `/tech-review rock` |
| `/site-review <seed>` | Review of how the seed shows on the site. No code edits. | `/site-review rock` |
| `/concept-review <seed>` | Review against CONCEPT.md. No code edits. | `/concept-review desert opus` |
| `/ask <question>` | One cheap direct answer about the repo. | `/ask what does cut_worker.py do?` |

A bad command gets a usage reply on the issue. Each command uses the role file in `.claude/agents/` (`seed-<seed>`,
`optimizer`, `tech-review`, `site-review`, `concept-review`); `/ask` has none.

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
| ask | 15 | $1 |
| reviews | 40 | $4 |
| optimize | 60 | $6 |
| explore | 80 | $8 |

The budget is a hard `--max-budget-usd` cap. The Claude CLI here has no turn-limit flag, so turns are stated in the
prompt only. The job also stops after 45 minutes. Runs on one issue queue up, one at a time. Edit the table at the top of `tools/agent_job.py`.

## Safety
- The repo is public. Only comments by the repo owner (`author_association == 'OWNER'`) start a job; for everyone else the job is skipped before any secret is used.
- Pushes to main auto-deploy to the live server, so the job only pushes `agent/*` branches and opens PRs. You merge.
- The job may not change `.github/`, `tools/`, `setup.sh` or `deploy/` (reverted before commit) and is told never to touch secrets.
- The token is only visible to the one step that runs `claude`.
- It spends your subscription usage. Do not paste secrets in issues: the issue text goes into the prompt.
