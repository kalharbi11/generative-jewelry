#!/usr/bin/env python3
"""Helper for .github/workflows/agent.yml (stdlib only).

  parse    < comment body      -> JSON job description on stdout, or usage message + exit 2
  scripted --job job.json      -> /check and /review: run `studio.py review` into agent-out/review/ (no model);
                                  writes agent-out/reply.md for /check. Exit 0 even when the review FAILs.
  prompt   --job job.json      -> job prompt on stdout (issue title/body come from env ISSUE_TITLE, ISSUE_BODY)
  usage    --issue N --command C --model M --result result.json  -> one ledger line on stdout
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS = ("haiku", "sonnet", "opus")

# command: (role file, needs a seed, edits allowed, default model, max turns, budget USD)
# A role file's own `model:` frontmatter overrides the default; a model word in the comment overrides both.
# /check and /review take an optional ring after the seed and run the scripted review first (no tokens);
# /check stops there (model None), /review adds one model pass over the finished report.
COMMANDS = {
    "ask":            (None,             False, False, "haiku",  15, 1),
    "check":          (None,             True,  False, None,     0,  0),
    "review":         (None,             True,  False, "sonnet", 25, 3),
    "tech-review":    ("tech-review",    True,  False, "sonnet", 40, 4),
    "site-review":    ("site-review",    True,  False, "sonnet", 40, 4),
    "concept-review": ("design-lead",    True,  False, "sonnet", 40, 4),
    "optimize":       ("optimizer",      True,  True,  "sonnet", 60, 6),
    "explore":        ("seed-{seed}",    True,  True,  "sonnet", 80, 8),
}
SCRIPTED = ("check", "review")
# the three briefs /review inlines, in report order: (section title, role file)
REVIEW_ROLES = (("Technical and castability", "tech-review"),
                ("Site and server fit", "site-review"),
                ("Concept and look", "design-lead"))

USAGE = """usage:
  /check <seed> [ring]                          scripted review only: numbers, extremes, sheets, timing. No model
  /review <seed> [ring] [model]                 the scripted review, then one model pass writes the final report
  /explore <seed> [haiku|sonnet|opus] <brief>   design exploration; may edit that seed's generator
  /optimize <seed> [model]                      proposals only, written to the seed's NOTES.md
  /tech-review <seed> [model]                   review, no code edits
  /site-review <seed> [model]
  /concept-review <seed> [model]                critique by the design lead, against CONCEPT.md
  /ask [model] <question>                       one cheap direct answer about the repo
[ring] is a specimen code (50-59-84-17-51/0.3.0.0.0/8.5) or control words (cuts=80 size=7); default all 50.
"""

SEED_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
# a ring after the seed: a specimen code and/or control=value words. Strict: these become argv words.
RING_WORD_RE = re.compile(r"^(?:[0-9]{1,3}(?:-[0-9]{1,3}){0,9}(?:/[0-9]{1,5}(?:\.[0-9]{1,5}){0,9}(?:/[0-9]{1,2}(?:\.[0-9]{1,2})?)?)?"
                          r"|[a-z][a-z_]{0,30}=[0-9]{1,5}(?:\.[0-9]{1,2})?)$")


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
        seed, colon, code = w[0].lower().partition(":")       # "rock:50-50-.../0.0.0.0.0/8.5" is fine too
        known = seeds(root)
        if not SEED_RE.match(seed) or seed not in known:
            raise UsageError("unknown seed '%s' (known: %s)" % (w[0][:40], ", ".join(known) or "none"))
        text = w[1] if len(w) > 1 else ""
        if colon and command not in SCRIPTED:
            raise UsageError("/%s takes a seed name, not a ring code" % command)
        if code:
            text = code + " " + text
        text = take_model(text)
    ring = None
    if command in SCRIPTED:
        words = text.split()
        if command == "review" and words and words[-1].lower() in MODELS:
            override = words.pop().lower()
        if len(words) > 12 or not all(RING_WORD_RE.match(w) for w in words):
            raise UsageError("/%s takes a seed and then only a ring code or control=value words" % command)
        code = [w for w in words if "=" not in w]
        if len(code) > 1:
            raise UsageError("/%s takes at most one specimen code" % command)
        ring = ["%s:%s" % (seed, code[0]) if code else seed] + [w for w in words if "=" in w]
        text = ""
    brief = text.strip()
    if command in ("ask", "explore") and not brief:
        raise UsageError("/%s needs a question or brief after it" % command)
    role = role.format(seed=seed) if role else None
    if not override and role and os.path.isfile(role_file(root, role)):
        fm = split_frontmatter(read(role_file(root, role)))[0].get("model", "")
        if fm in MODELS:
            model = fm
    if command == "check":
        override = None
    return {"command": command, "role": role, "seed": seed, "model": override or model, "brief": brief,
            "max_turns": turns, "budget_usd": budget, "edits": edits, "ring": ring,
            "scripted": command in SCRIPTED, "needs_model": model is not None}


CLOSING = """\
---
Rules for this job (fixed):
- Work only in this repository checkout. Read seeds/{seed}/SEED.md first{seed_tail}.
- Stay within about {turns} turns and ${budget} of budget; stop and report when you are near either.
- Save any screenshots or other outputs under agent-out/ (create it). Studio commands: python studio/studio.py ...
- {edit_rule}
- Never touch .github/, tools/, setup.sh, deploy/ or any secrets or env files. Never run git push or gh.
- Your last action: write your final reply as markdown to agent-out/reply.md. {words} Include the exact
  studio commands you used (so the owner can re-run them). Mention screenshot file names in agent-out/.
"""


REVIEW_INTRO = """\
You write the final review of one ring for the owner of a generative jewelry studio. A script has already
done the measuring: agent-out/review/report.md (summary table first, one section per check, each with a
PASS / WARN / FAIL computed by rule) and the PNG sheets next to it (ring.png, one sweep_<control>.png per
control). Read report.md first, then look at the sheets. Read seeds/{seed}/SEED.md and, if present, LOOK.md
and the top of NOTES.md; CONCEPT.md sections 1, 2, 5 and 6. Do not re-run builds, sweeps or exports unless a
number in the report looks wrong; if you do, say which and why. Never read a generator whole.

One job covers all three sections below on purpose: they share the same report, sheets and files, so one
context (cached once) is far cheaper than three separate review jobs. The briefs are the studio's own role
files; where they tell you to measure something, the script's number stands in for it.
"""

REVIEW_OUTPUT = """\
## Write agent-out/reply.md (under 400 words) exactly in this shape
### Technical and castability
### Site and server fit
### Concept and look
(each: 2 to 5 bullets, numbers from the report, name the sheet file when you refer to an image)
**Verdict:** ready / ready with changes / not ready, and one sentence why.
Then one line: the scripted summary (copy the overall result and any WARN/FAIL section names).
"""


def build_review_prompt(job, root=ROOT):
    parts = [REVIEW_INTRO.format(seed=job["seed"]).strip()]
    for title, role in REVIEW_ROLES:
        p = role_file(root, role)
        text = split_frontmatter(read(p))[1].strip() if os.path.isfile(p) else "(%s.md is missing; use judgment)" % role
        parts.append("## Brief for \"%s\" (from .claude/agents/%s.md)\n\n%s" % (title, role, text))
    parts.append("## Ring under review\n\n`%s`" % " ".join(job["ring"] or [job["seed"]]))
    parts.append(REVIEW_OUTPUT.strip())
    return parts


def build_prompt(job, title, body, root=ROOT):
    parts = []
    if job["command"] == "review":
        parts = build_review_prompt(job, root)
    elif job["role"]:
        p = role_file(root, job["role"])
        if os.path.isfile(p):
            parts.append(split_frontmatter(read(p))[1].strip())
        else:
            parts.append("(Role file .claude/agents/%s.md is missing; act as a careful %s.)" % (job["role"], job["command"]))
    else:
        parts.append("You answer one question about this repository, directly and briefly. Do not edit files.")
    if job["command"] != "review":
        parts.append("## Task (/%s%s)\n\n%s" % (job["command"], " " + job["seed"] if job["seed"] else "",
                                                job["brief"] or "(no extra brief; do the role's standard job)"))
    if title.strip() or body.strip():
        parts.append("## Issue: %s\n\n%s" % (title.strip() or "(untitled)", body.strip() or "(empty)"))
    if job["command"] == "optimize":
        edit_rule = "Proposals only: write them to seeds/%s/NOTES.md. Do not change generator code." % job["seed"]
    elif job["edits"]:
        edit_rule = "You may edit files under seeds/%s/ (the generator, SEED.md, NOTES.md). Do not edit other seeds." % job["seed"]
    else:
        edit_rule = "Do not edit any repository files (only write under agent-out/)."
    parts.append(CLOSING.format(seed=job["seed"] or "<seed>", turns=job["max_turns"], budget=job["budget_usd"],
                                edit_rule=edit_rule,
                                words="Use the shape given above." if job["command"] == "review" else "Under 300 words.",
                                seed_tail="" if job["seed"] else " (if the question concerns a seed)"))
    return "\n\n".join(parts) + "\n"


def run_scripted(job, out_dir, root=ROOT, run=subprocess.run):
    """the no-model layer of /check and /review: `studio.py review` into out_dir. -> exit code of the review.
    For /check, writes agent-out/reply.md: the summary table and the overall result."""
    os.makedirs(out_dir, exist_ok=True)
    cmd = [sys.executable, os.path.join(root, "studio", "studio.py"), "review"] + list(job["ring"]) + ["-o", out_dir]
    with open(os.path.join(out_dir, "review.log"), "w") as log:
        rc = run(cmd, cwd=root, stdout=log, stderr=subprocess.STDOUT).returncode
    report = os.path.join(out_dir, "report.md")
    reply = os.path.join(os.path.dirname(out_dir.rstrip("/")) or ".", "reply.md")
    if job["command"] == "check":
        if os.path.isfile(report):
            lines = read(report).splitlines()
            # title, the overall line and the summary table: everything before the first section
            head = []
            for ln in lines:
                if ln.startswith("## "):
                    break
                head.append(ln)
            text = "\n".join(head).strip() + "\n\nFull report and sheets: the artifact below (`review/report.md`).\n"
        else:
            text = "The scripted review did not finish (exit %d). See `review/review.log` in the artifact.\n" % rc
        with open(reply, "w", encoding="utf-8") as f:
            f.write(text)
    return rc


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
    p = sub.add_parser("scripted")
    p.add_argument("--job", required=True)
    p.add_argument("--out", default="agent-out/review")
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
    elif a.cmd == "scripted":
        rc = run_scripted(json.loads(read(a.job)), os.path.abspath(a.out), a.root)
        print("scripted review exit %d" % rc)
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
