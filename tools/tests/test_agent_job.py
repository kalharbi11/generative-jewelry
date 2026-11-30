import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent_job as aj  # noqa: E402


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        for s in ("rock", "desert"):
            os.makedirs(os.path.join(self.root, "seeds", s))
        os.makedirs(os.path.join(self.root, ".claude", "agents"))
        with open(os.path.join(self.root, ".claude", "agents", "optimizer.md"), "w") as f:
            f.write("---\nname: optimizer\nmodel: opus\n---\nBody here.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def p(self, body):
        return aj.parse(body, self.root)

    def test_ask(self):
        j = self.p("/ask what does server.py do?")
        self.assertEqual((j["command"], j["role"], j["seed"], j["model"], j["edits"]),
                         ("ask", None, None, "haiku", False))
        self.assertEqual(j["brief"], "what does server.py do?")
        self.assertEqual((j["max_turns"], j["budget_usd"]), (15, 1))

    def test_ask_model_override(self):
        self.assertEqual(self.p("/ask sonnet why?")["model"], "sonnet")

    def test_explore(self):
        j = self.p("/explore rock bolder cuts\nand a second line")
        self.assertEqual((j["role"], j["seed"], j["edits"], j["max_turns"]), ("seed-rock", "rock", True, 80))
        self.assertEqual(j["brief"], "bolder cuts\nand a second line")

    def test_model_after_seed_and_after_command(self):
        self.assertEqual(self.p("/explore rock opus go wild")["model"], "opus")
        self.assertEqual(self.p("/explore opus rock go wild")["model"], "opus")

    def test_optimize_role_model_from_frontmatter(self):
        j = self.p("/optimize desert")
        self.assertEqual((j["role"], j["model"], j["edits"], j["budget_usd"]), ("optimizer", "opus", True, 6))
        self.assertEqual(self.p("/optimize desert haiku")["model"], "haiku")

    def test_reviews_no_edits(self):
        for c, role in (("tech-review", "tech-review"), ("site-review", "site-review"),
                        ("concept-review", "design-lead")):
            j = self.p("/%s rock" % c)
            self.assertEqual((j["role"], j["edits"], j["max_turns"]), (role, False, 40))

    def test_roles_exist_in_repo(self):
        # every role a command names must be a real file in .claude/agents/ of this repository
        for c, (role, *_rest) in aj.COMMANDS.items():
            for r in ([role.format(seed=s) for s in aj.seeds(aj.ROOT) if aj.SEED_RE.match(s)] if role else []):
                self.assertTrue(os.path.isfile(aj.role_file(aj.ROOT, r)), "/%s needs .claude/agents/%s.md" % (c, r))
        for _t, r in aj.REVIEW_ROLES:
            self.assertTrue(os.path.isfile(aj.role_file(aj.ROOT, r)), r)

    def test_check_and_review(self):
        j = self.p("/check rock")
        self.assertEqual((j["ring"], j["model"], j["scripted"], j["needs_model"]), (["rock"], None, True, False))
        j = self.p("/check desert 50-59-84-17-51/0.3.0.0.0/8.5 lace=70 size=7.25")
        self.assertEqual(j["ring"], ["desert:50-59-84-17-51/0.3.0.0.0/8.5", "lace=70", "size=7.25"])
        self.assertEqual(self.p("/check rock:10-20-30-40-50")["ring"], ["rock:10-20-30-40-50"])
        j = self.p("/review rock cuts=80 opus")
        self.assertEqual((j["ring"], j["model"], j["needs_model"], j["edits"]), (["rock", "cuts=80"], "opus", True, False))
        self.assertEqual(self.p("/review rock")["model"], "sonnet")
        for bad in ("/check", "/check rock; rm -rf /", "/check rock $(id)", "/check rock cuts=80`x`",
                    "/check rock 1-2-3 4-5-6", "/review rock please look", "/tech-review rock:1-2-3"):
            with self.assertRaises(aj.UsageError, msg=bad):
                self.p(bad)

    def test_review_prompt_inlines_three_briefs(self):
        for r in ("tech-review", "site-review", "design-lead"):
            with open(os.path.join(self.root, ".claude", "agents", r + ".md"), "w") as f:
                f.write("---\nname: %s\n---\nBRIEF %s\n" % (r, r))
        j = self.p("/review rock cuts=80")
        text = aj.build_prompt(j, "", "", self.root)
        for r in ("BRIEF tech-review", "BRIEF site-review", "BRIEF design-lead", "agent-out/review/report.md",
                  "`rock cuts=80`", "**Verdict:**", "Do not edit any repository files"):
            self.assertIn(r, text)
        self.assertNotIn("## Issue", text)

    def test_run_scripted_check_reply(self):
        out = os.path.join(self.root, "agent-out", "review")
        seen = {}

        def fake_run(cmd, cwd, stdout, stderr):
            seen["cmd"] = cmd
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, "report.md"), "w") as f:
                f.write("# Review: `x`\n\nOverall: **WARN**\n\n| section | result |\n|---|---|\n| a | WARN |\n\n## a\n\nbody\n")

            class R:
                returncode = 0
            return R()
        rc = aj.run_scripted(self.p("/check rock cuts=80"), out, self.root, run=fake_run)
        self.assertEqual(rc, 0)
        self.assertEqual(seen["cmd"][-5:], ["review", "rock", "cuts=80", "-o", out])
        with open(os.path.join(self.root, "agent-out", "reply.md")) as f:
            reply = f.read()
        self.assertIn("| a | WARN |", reply)
        self.assertNotIn("body", reply)

    def test_errors(self):
        for bad in ("/nope x", "/explore ghost idea", "/explore", "/ask", "/tech-review ../x", "hello", "/explore rock"):
            with self.assertRaises(aj.UsageError, msg=bad):
                self.p(bad)

    def test_cli_exit_code(self):
        import io
        from contextlib import redirect_stdout
        for body, code in (("/ask hi", 0), ("/bogus", 2)):
            sys.stdin = io.StringIO(body)
            try:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(aj.main(["parse", "--root", self.root]), code)
            finally:
                sys.stdin = sys.__stdin__

    def test_prompt_and_usage(self):
        j = self.p("/optimize desert")
        text = aj.build_prompt(j, "Title", "Body", self.root)
        self.assertIn("Body here.", text)
        self.assertIn("agent-out/reply.md", text)
        self.assertIn("seeds/desert/SEED.md", text)
        line = aj.usage_line("7", "ask", "haiku", {"num_turns": 3, "total_cost_usd": 0.1234,
                                                    "duration_ms": 5000, "usage": {"input_tokens": 10, "output_tokens": 5}})
        self.assertIn("#7", line)
        self.assertIn("tokens 15", line)
        self.assertIn("$0.12", line)
        json.dumps(j)


if __name__ == "__main__":
    unittest.main()
