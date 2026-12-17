import unittest

from spirepilot.ai.report import history, paired, recheck


def record(seed, hero, strategy, floor, result="loss"):
    return {
        "seed": seed,
        "hero": hero,
        "result": result,
        "strategy": strategy,
        "act": 1 if floor <= 17 else 2 if floor <= 33 else 3,
        "floor": floor,
    }


class ReportTests(unittest.TestCase):
    def test_different_builds_budgets_and_parameters_cannot_be_pooled(self):
        first = dict(record("X", "Silent", "hybrid", 17), budget=512, build="42", fingerprint="abc")
        for parameter in (dict(budget=1024), dict(fingerprint="def"), dict(build="43")):
            other = dict(first, seed="Y", **parameter)
            with self.assertRaises(ValueError):
                paired([first, other])
            with self.assertRaises(ValueError):
                recheck([first], [other])
        self.assertEqual(
            paired([first, dict(first, strategy="ppo", budget=0)])["settings"]["budget"], "512"
        )

    def test_recheck_is_separate_and_requires_new_seeds(self):
        primary = [record("X", "Silent", "hybrid", 30)]
        extra = record("Y", "Silent", "hybrid", 48, "win")
        stats = recheck(primary, [extra])["all"]["hybrid"]
        self.assertEqual((stats["wins"], stats["n"]), (1, 1))
        self.assertEqual(stats["examples"], [dict(hero="Silent", seed="Y")])
        for invalid in (dict(extra, seed="X"), dict(extra, hero="Fool"), dict(extra, strategy="mcts")):
            with self.assertRaises(ValueError):
                recheck(primary, [invalid])

    def test_compare_run_pairs_and_cluster_by_seed(self):
        rows = []
        for i in range(12):
            for hero, diff in (("Regent", 2), ("Fool", -1)):
                rows.append(record(i, hero, "hybrid", 20 + diff))
                rows.append(record(i, hero, "heuristic", 20))
        data = paired(rows)
        self.assertEqual(data["runs"], 48)
        self.assertEqual(data["seeds"], 12)
        compare = data["summary"]["all"]["heuristic"]["compared"]
        self.assertEqual(compare, dict(change=0.5, interval=[0.5, 0.5], above=12, below=12, ties=0))
        self.assertEqual(data["summary"]["Fool"]["hybrid"]["act2"], 12)

    def test_incomplete_and_failed_experiments_cannot_be_summarized_as_successful(self):
        first = record(1, "Regent", "hybrid", 48, "win")
        for rows in (
            [],
            [first, first],
            [first, record(2, "Regent", "ppo", 1)],
            [record(1, "Regent", "hybrid", 14, "limit")],
            [record(1, "Regent", "hybrid", 7, "error")],
        ):
            with self.assertRaises(ValueError):
                paired(rows)
        data = paired([first], [record(1, "Regent", "hybrid", 48)])
        self.assertEqual(data["summary"]["Regent"]["reference"]["wins"], 0)
        self.assertEqual(data["summary"]["Regent"]["hybrid"]["wins"], 1)

    def test_training_is_cumulative_within_each_phase(self):
        row = dict(steps=5, total_steps=5, episodes=2, interactions=8, avg_floor=14, wins=1, truncated=0)
        rows = [row, dict(row, total_steps=10, episodes=4, interactions=23, avg_floor=34)]
        stage = history(rows)[0]
        self.assertEqual((stage["wins"], stage["samples"], stage["interactions"]), (2, 10, 23))
        with self.assertRaises(ValueError):
            history(rows[1:])
