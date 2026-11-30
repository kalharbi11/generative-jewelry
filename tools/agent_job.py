#!/usr/bin/env python3
"""Helper for .github/workflows/agent.yml (stdlib only).

  parse   < comment body      -> JSON job description on stdout, or usage message + exit 2
  prompt  --job job.json      -> job prompt on stdout (issue title/body come from env ISSUE_TITLE, ISSUE_BODY)
  usage   --issue N --command C --model M --result result.json  -> one ledger line on stdout
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS = ("haiku", "sonnet", "opus")

# command: (role file, needs a seed, edits allowed, default model, max turns, budget USD)
# A role file's own `model:` frontmatter overrides the default; a model word in the comment overrides both.
COMMANDS = {
    "ask":            (None,             False, False, "haiku",  15, 1),
    "tech-review":    ("tech-review",    True,  False, "sonnet", 40, 4),
    "site-review":    ("site-review",    True,  False, "sonnet", 40, 4),
    "concept-review": ("concept-review", True,  False, "sonnet", 40, 4),
    "optimize":       ("optimizer",      True,  True,  "sonnet", 60, 6),
    "explore":        ("seed-{seed}",    True,  True,  "sonnet", 80, 8),
}

USAGE = """usage:
  /explore <seed> [haiku|sonnet|opus] <brief>   design exploration; may edit that seed's generator
  /optimize <seed> [model]                      proposals only, written to the seed's NOTES.md
  /tech-review <seed> [model]                   review, no code edits
  /site-review <seed> [model]
  /concept-review <seed> [model]
  /ask [model] <question>                       one cheap direct answer about the repo
"""

SEED_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class UsageError(Exception):
    pass


def seeds(root):
    d = os.path.join(root, "seeds")
    return sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))) if os.path.isdir(d) else []


def role_file(root, role):
    return os.path.join(root, ".claude", "agents", role + ".md")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def split_frontmatter(text):
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            meta[k.strip()] = v.strip().strip("\"'")
    return meta, m.group(2)


def parse(body, root=ROOT):
    lines = body.strip().splitlines()
    if not lines or not lines[0].startswith("/"):
        raise UsageError("comment does not start with a /command")
    first, _, rest = body.strip().partition("\n")
    words = first.split(None, 1)
    command = words[0][1:].lower()
    if command not in COMMANDS:
        raise UsageError("unknown command /%s" % command)
    role, needs_seed, edits, model, turns, budget = COMMANDS[command]
    text = ((words[1] if len(words) > 1 else "") + ("\n" + rest if rest.strip() else "")).strip()
    override = None

    def take_model(t):
        nonlocal override
        w = t.split(None, 1)
        if w and w[0].lower() in MODELS:
            override = w[0].lower()
            return w[1] if len(w) > 1 else ""
        return t

    text = take_model(text)
    seed = None
    if needs_seed:
        w = text.split(None, 1)
        if not w:
            raise UsageError("/%s needs a seed name" % command)
        seed = w[0].lower()
        known = seeds(root)
        if not SEED_RE.match(seed) or seed not in known:
            raise UsageError("unknown seed '%s' (known: %s)" % (w[0][:40], ", ".join(known) or "none"))
        text = w[1] if len(w) > 1 else ""
        text = take_model(text)
    brief = text.strip()
    if command in ("ask", "explore") and not brief:
        raise UsageError("/%s needs a question or brief after it" % command)
    role = role.format(seed=seed) if role else None
    if not override and role and os.path.isfile(role_file(root, role)):
        fm = split_frontmatter(read(role_file(root, role)))[0].get("model", "")
        if fm in MODELS:
            model = fm
    return {"command": command, "role": role, "seed": seed, "model": override or model, "brief": brief,
            "max_turns": turns, "budget_usd": budget, "edits": edits}


CLOSING = """\
---
Rules for this job (fixed):
- Work only in this repository checkout. Read seeds/{seed}/SEED.md first{seed_tail}.
- Stay within about {turns} turns and ${budget} of budget; stop and report when you are near either.
- Save any screenshots or other outputs under agent-out/ (create it). Studio commands: python studio/studio.py ...
- {edit_rule}
- Never touch .github/, tools/, setup.sh, deploy/ or any secrets or env files. Never run git push or gh.
- Your last action: write your final reply as markdown to agent-out/reply.md. Under 300 words. Include the exact
  studio commands you used (so the owner can re-run them). Mention screenshot file names in agent-out/.
"""


def build_prompt(job, title, body, root=ROOT):
    parts = []
    if job["role"]:
        p = role_file(root, job["role"])
        if os.path.isfile(p):
            parts.append(split_frontmatter(read(p))[1].strip())
        else:
            parts.append("(Role file .claude/agents/%s.md is missing; act as a careful %s.)" % (job["role"], job["command"]))
    else:
        parts.append("You answer one question about this repository, directly and briefly. Do not edit files.")
    parts.append("## Task (/%s%s)\n\n%s" % (job["command"], " " + job["seed"] if job["seed"] else "",
                                            job["brief"] or "(no extra brief; do the role's standard job)"))
    parts.append("## Issue: %s\n\n%s" % (title.strip() or "(untitled)", body.strip() or "(empty)"))
    if job["command"] == "optimize":
        edit_rule = "Proposals only: write them to seeds/%s/NOTES.md. Do not change generator code." % job["seed"]
    elif job["edits"]:
        edit_rule = "You may edit files under seeds/%s/ (the generator, SEED.md, NOTES.md). Do not edit other seeds." % job["seed"]
    else:
        edit_rule = "Do not edit any repository files (only write under agent-out/)."
    parts.append(CLOSING.format(seed=job["seed"] or "<seed>", turns=job["max_turns"], budget=job["budget_usd"],
                                edit_rule=edit_rule,
                                seed_tail="" if job["seed"] else " (if the question concerns a seed)"))
    return "\n\n".join(parts) + "\n"


def usage_line(issue, command, model, result, now=None):
    u = result.get("usage") or {}
    toks = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens",
                                             "cache_creation_input_tokens", "cache_read_input_tokens"))
    now = now or datetime.now(timezone.utc)
    return "%s | #%s | /%s | %s | turns %s | tokens %s | $%.2f | %.0fs" % (
        now.strftime("%Y-%m-%d"), issue, command, model, result.get("num_turns", "?"), toks,
        float(result.get("total_cost_usd") or 0), float(result.get("duration_ms") or 0) / 1000)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("parse")
    p.add_argument("--root", default=ROOT)
    p = sub.add_parser("prompt")
    p.add_argument("--job", required=True)
    p.add_argument("--root", default=ROOT)
    p = sub.add_parser("usage")
    p.add_argument("--issue", required=True)
    p.add_argument("--command", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--result", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "parse":
        try:
            print(json.dumps(parse(sys.stdin.read(), a.root)))
        except UsageError as e:
            print("Could not run this: %s\n\n%s" % (e, USAGE))
            return 2
    elif a.cmd == "prompt":
        job = json.loads(read(a.job))
        sys.stdout.write(build_prompt(job, os.environ.get("ISSUE_TITLE", ""), os.environ.get("ISSUE_BODY", ""), a.root))
    else:
        try:
            result = json.loads(read(a.result))
            if not isinstance(result, dict):
                result = {}
        except (OSError, ValueError):
            result = {}
        print(usage_line(a.issue, a.command, a.model, result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
