import unittest

from spirepilot.ai.__main__ import parser
from spirepilot.ai.model import Model
from spirepilot.ai.openings import Opening, summarize
from spirepilot.ai.registry import STYLES
from spirepilot.ai.report import builds
from tests.test_experts import observe


class OpeningTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(seed="S1", hero="Regent", strategy="base", floor=17, result="loss")
        self.opening = Opening(Model(), "Regent", 2)
        self.before = observe(options=["GLOW", "BIG_BANG", "FOO"])
        self.opening.observe(self.before)

    def test_confirmed_deck_and_shared_evidence(self):
        trace = self.opening
        trace.draft(self.before, [1])
        self.assertEqual(trace.chosen, {"Regent.forge", "Regent.stars"})
        with self.assertRaises(ValueError):
            trace.result(self.row)
        after = observe(["BIG_BANG"], options=["PARRY"])
        trace.observe(after)
        self.assertFalse(trace.paired)
        trace.draft(after, [0])
        # Only the actual next observation can confirm the payoff.
        trace.observe(observe(["BIG_BANG", "PARRY"]))
        self.assertEqual(trace.paired, {"Regent.forge"})
        trace.draft(self.before, [])
        story = trace.result(self.row)
        self.assertEqual([e["card"] for e in story["rewards"]], ["BIG_BANG", "PARRY"])
        self.assertEqual(len(story["experts"]), 5)
        self.assertGreater(story["rewards"][1]["after"][1], story["rewards"][0]["after"][1])

    def test_colorless_skip_and_alternative(self):
        t = self.opening
        self.before.frame["choices"][2]["colorless"] = True
        self.before.frame["choices"].append(dict(op="alternative", key="BEGONE"))
        t.draft(self.before, [])
        t.observe(self.before)
        self.assertIn("Regent.colorless", t.offered)
        self.assertNotIn("Regent.minions", t.offered)
        self.assertFalse(t.chosen)
        t.draft(self.before, [2])
        # A replaced or transformed card still counts as chosen, not as owned.
        t.observe(self.before)
        self.assertEqual(t.chosen, {"Regent.colorless"})
        self.assertFalse(t.paired)
        self.assertFalse(t.majority)
        self.assertEqual(t.events[0]["card"], "跳过")
        self.assertEqual(t.events[1]["after"], t.start)

    def test_denominator_is_games_including_early_losses(self):
        t = self.opening
        s1 = t.result(self.row)
        for _ in range(2):
            t.draft(self.before, [1])
            t.observe(self.before)
        s2 = t.result(dict(self.row, seed="S2", floor=48, result="win"))
        stats = summarize([s1, s2], {"base": STYLES["Regent"]})[0]
        self.assertEqual((stats["runs"], stats["floor"], stats["wins"]), (2, 32.5, 1))
        self.assertEqual(stats["styles"][0]["chosen"], 1)

    def test_mismatched_or_incomplete_runs_rejected(self):
        s = self.opening.result(self.row)
        styles = dict(base=STYLES["Regent"], candidate=STYLES["Regent"])
        for invalid in [s, dict(s, strategy="candidate", seed="S2"), dict(s, result="limit", seed="S2")]:
            with self.assertRaises(ValueError):
                summarize([s, invalid], styles)

    def test_cli_defaults(self):
        args = parser().parse_args(["openings", "--output", "example.json"])
        self.assertEqual((args.hero, args.rewards, args.candidate), ("Regent", 7, []))

    def test_report_recomputes_opening_totals_and_rejects_unsupported_claims(self):
        examples = [self.opening.result(self.row)]
        stats = summarize(examples, {"base": STYLES["Regent"]})
        data = dict(hero="Regent", stories=examples, summary=stats)
        self.assertEqual(builds(data)["summary"][0]["compared"]["ties"], 1)
        stats[0]["styles"][1]["majority"] = 1
        with self.assertRaises(ValueError):
            builds(data)
