import tempfile
import unittest
from pathlib import Path

from spirepilot.ai.__main__ import parser
from spirepilot.ai.model import Model
from spirepilot.ai.training import Episode, configuration, outcome, output_paths


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.args = parser().parse_args(
            [
                "train",
                "--output",
                str(self.base / "policy.json"),
                "--save-every",
                "10",
                "--metrics",
                str(self.base / "curves.csv"),
                "--results",
                str(self.base / "trials.csv"),
            ]
        )
        configuration(self.args)

    def test_protect_current_and_future_snapshots(self):
        output_paths(self.args, 0)
        self.assertEqual(list(self.base.iterdir()), [])
        for name in ["curves.csv", "policy.json", "policy-12.json", "policy-24.json"]:
            self.args.results = self.base / name
            with self.assertRaises(ValueError):
                output_paths(self.args, 0)
        self.args.results = self.base / "existing.csv"
        self.args.results.write_text("original", encoding="utf8")
        with self.assertRaises(ValueError):
            output_paths(self.args, 0)
        self.assertEqual(self.args.results.read_text(encoding="utf8"), "original")

    def test_index_and_roster_remain_aligned_after_resume(self):
        ep = Episode([], 0, "limit", 1, interactions=15, simulations=64)
        self.assertEqual(
            outcome(self.args, 9, ep),
            dict(
                episode=10,
                seed="TRAIN-10",
                hero="Regent",
                result="limit",
                floor=1,
                interactions=15,
                samples=0,
                simulations=64,
            ),
        )
        self.args.hero = "Fool"
        self.assertEqual(outcome(self.args, 9, ep)["hero"], "Fool")

    def test_model_fingerprint_ignores_metadata_and_detects_parameter_changes(self):
        model = Model.load()
        model.save(self.args.output, metadata={"more": 4})
        clone = Model.load(self.args.output)
        self.assertEqual(model.fingerprint(), clone.fingerprint())
        clone.params["Regent.forge"] = tuple(1.0 + x for x in clone.params["Regent.forge"])
        self.assertNotEqual(model.fingerprint(), clone.fingerprint())

    def test_checkpoint_order_is_canonical(self):
        a = Model(params={"pick/Fool/card/Z": (0.4,), "pick/Fool/card/A": (0.1,)})
        b = Model(params={"pick/Fool/card/A": (0.1,), "pick/Fool/card/Z": (0.4,)})
        a.save(self.base / "a.json")
        b.save(self.base / "b.json")
        self.assertEqual((self.base / "a.json").read_bytes(), (self.base / "b.json").read_bytes())
