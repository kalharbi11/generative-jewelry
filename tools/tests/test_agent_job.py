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
        for c in ("tech-review", "site-review", "concept-review"):
            j = self.p("/%s rock" % c)
            self.assertEqual((j["role"], j["edits"], j["max_turns"]), (c, False, 40))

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
