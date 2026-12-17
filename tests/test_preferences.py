"""Learning must change the intended options and nothing else."""

import json
import math
import random
import tempfile
import unittest
from pathlib import Path

from spirepilot.ai.__main__ import parser
from spirepilot.ai.evaluate import combine
from spirepilot.ai.model import Model
from spirepilot.ai.observation import Memory
from spirepilot.ai.ppo import Step, Trainer, policy_gradient, returns
from spirepilot.ai.registry import HEROES
from spirepilot.ai.team import Squad
from spirepilot.ai.training import Practice, configuration, snapshot_path
from tests.test_experts import draft, observe


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "model.json"
        self.model = Model()
        self.obs = self.model.encode(observe(["GLOW"], options=["A", "B", "A"]))

    def test_sparse_gradient_sums_duplicate_cards(self):
        obs = self.obs
        a, b, c, skip = obs.preferences
        self.assertEqual(
            (a, b, c, skip), ("pick/Regent/card/A", "pick/Regent/card/B", "pick/Regent/card/A", "")
        )
        grad = {a: [0.0], b: [0.0]}
        policy_gradient(obs, self.model.forward(obs), 0, 1.0, 0.0, grad)
        for key in (a, b):

            def objective(eps, key=key):
                model = Model(params={key: (eps,)})
                return math.log(model.policy(obs)[0])

            self.assertAlmostEqual(grad[key][0], (objective(1e-5) - objective(-1e-5)) / 2e-5, places=7)

    def test_frozen_policy_and_recoverable_sparse_optimizer(self):
        learner = Trainer(self.model, campaign=True, preferences=True)
        obs = self.obs
        before = self.model.policy(obs)
        sample = Step(obs, 0, math.log(before[0]), 0.0, 1.0)
        learner.update(returns([sample]), random.Random(3), epochs=1)
        self.assertGreater(learner.model.policy(obs)[0], before[0])
        self.assertEqual(
            [k for k, v in self.model.params.items() if learner.model.params[k] != v], ["run/value"]
        )
        self.assertEqual(
            learner.model.params.keys() - self.model.params.keys(), set(obs.preferences) - {""}
        )
        other = self.model.encode(observe(hero="Silent", options=["A", "B"]))
        self.assertEqual(learner.model.policy(other), self.model.policy(other))
        learner.model.save(self.path, optimizer=learner.state())
        restored, _, opt = Model.read(self.path)
        resumed = Trainer(restored, opt, campaign=True, preferences=True)
        for obj in (learner, resumed):
            obj.update(returns([sample]), random.Random(4), epochs=1)
        self.assertEqual(resumed.model.params, learner.model.params)
        self.assertEqual(resumed.state(), learner.state())
        # An extra key must never be interpreted as a parameter or executable.
        data = json.loads(self.path.read_text(encoding="utf8"))
        data["params"]["pick/other/card/INVALID"] = [1.0]
        self.path.write_text(json.dumps(data), encoding="utf8")
        with self.assertRaises(ValueError):
            Model.load(self.path)

    def test_best_group_wins_and_stale_preferences_are_removed(self):
        a = Model(params={"pick/Regent/card/A": (1.0,), "pick/Fool/relic/R": (0.5,)})
        b = Model(params={"pick/Regent/card/B": (0.75,), "pick/Fool/relic/Q": (1.0,)})
        rows = [
            dict(
                seed="same",
                strategy=k,
                hero=h,
                result="win" if k == "next" and h == "Regent" else "loss",
                floor=48,
            )
            for k in ("base", "next")
            for h in HEROES
        ]
        best, selected = combine({"base": a, "next": b}, rows)
        self.assertEqual(selected["Regent"], "next")
        self.assertEqual(selected["Fool"], "base")
        self.assertEqual(
            best.params.keys() - self.model.params.keys(), {"pick/Regent/card/B", "pick/Fool/relic/R"}
        )

    def test_visible_selection_cannot_skip_a_useful_consumable_by_default(self):
        f = draft(options=["A", "B"])
        f.update(kind="select", detail={"cause": "ATTACK_POTION"})
        f["choices"][1].update(stats={"Damage": 16}, category="Attack")
        with Squad(self.model) as team:
            self.assertEqual(team.decide(team.observe(f), "hybrid").picks, [1])
        f.update(detail={"cause": "NEOWS_FURY"}, max=2)
        self.assertEqual(self.model.encode(Memory().observe(f)).choices, ((1, 0),))

    def test_resume_inherits_task_and_schedule_while_lr_is_overridable(self):
        meta = dict(
            campaign=True,
            preferences=True,
            prefix="REG",
            roster="Regent",
            language="en",
            ascension=4,
            limit=3400,
            group=8,
            epochs=2,
            batch=128,
            lr=0.006,
            budget=512,
        )
        self.model.save(self.path, metadata=meta, optimizer=Trainer(self.model).state())
        args = parser().parse_args(["train", "--resume", str(self.path), "--lr", ".002"])
        configuration(args)
        self.assertEqual(
            (args.campaign, args.preferences, args.hero, args.prefix, args.lang, args.ascension),
            (True, True, "Regent", "REG", "en", 4),
        )
        self.assertEqual(
            (args.lr, args.simulations, args.epochs, args.group, args.batch), (0.002, 512, 2, 8, 128)
        )
        self.model.save(self.path, metadata=meta)
        with self.assertRaisesRegex(ValueError, "--init"):
            configuration(args)

    def test_forecast_uses_a_copy_of_the_owned_deck_and_matches_the_real_gate(self):
        with Squad(self.model) as bots:
            obs = bots.observe(draft(options=["FURNACE", "GLOW", "NEUTRAL"]))
            owned = list(obs.frame["player"]["deckIds"])
            before = self.model.describe(obs)
            options = bots.describe(obs)["draft"]["options"]
            self.assertAlmostEqual(sum(o["policy"] for o in options), 1.0, places=4)
            self.assertEqual(options[0]["expert"], "铸剑")
            self.assertEqual(options[1]["expert"], "星星")
            self.assertNotIn("expert", options[2])
            self.assertEqual(obs.frame["player"]["deckIds"], owned)
            self.assertEqual(self.model.describe(obs), before)
            actual = self.model.describe(observe(["FURNACE"]))
            self.assertEqual(options[0]["after"], actual["experts"][1]["weight"])

    def test_defaults_rotate_over_solo_heroes(self):
        args = parser().parse_args(["train"])
        configuration(args)
        self.assertFalse(args.mixed)
        self.assertFalse(args.preferences)
        self.assertFalse(args.campaign)
        self.assertIsNone(args.hero)
        self.assertEqual(args.prefix, "TRAIN")
        self.assertEqual(args.group, 12)

    def test_snapshot_names_follow_completed_batch_count(self):
        self.assertIsNone(snapshot_path(self.path, 100, 84, 96))
        self.assertEqual(snapshot_path(self.path, 100, 96, 108).name, "model-108.json")
        self.assertIsNone(snapshot_path(self.path, None, 0, 24))

    def test_practice_uses_actual_acquisitions_and_only_pays_once(self):
        practice = Practice("Regent.forge", self.model.styles)
        self.assertEqual(practice.observe(observe().frame), 0)
        self.assertEqual(practice.observe(observe(["FURNACE"]).frame), 2.5)
        self.assertEqual(practice.observe(observe(["FURNACE", "FURNACE"]).frame), 0)
        self.assertEqual(practice.observe(observe([]).frame), 0)
        self.assertEqual(practice.observe(observe(["FURNACE", "PARRY"]).frame), 5.25)
        self.assertEqual(practice.observe(observe(["FURNACE", "PARRY"]).frame), 0)

    def test_practice_guidance_is_separate_from_the_deployed_policy(self):
        practice = Practice("Regent.minions", self.model.styles)
        self.assertIsNone(practice.explore(self.obs))
        prompt = observe(options=["BEGONE", "A", "B"])
        original = self.model.encode(prompt)
        biased = practice.explore(original)
        self.assertEqual(original.style_offers(practice.target), (0,))
        self.assertGreater(self.model.policy(biased)[0], self.model.policy(original)[0])
        self.assertEqual(original, self.model.encode(prompt))
        learner = Trainer(self.model, campaign=True, practice=practice.target)
        step = Step(biased, 0, math.log(self.model.policy(biased)[0]), 0.0, 1.0)
        learner.update(returns([step]), random.Random(2), epochs=1)
        changed = {k for k, v in learner.model.params.items() if v != self.model.params.get(k)}
        self.assertEqual(changed, {"Regent.minions", "pick/Regent/card/BEGONE"})
        with self.assertRaises(ValueError):
            Trainer(self.model, campaign=True, practice="Regent.open")
        with self.assertRaises(ValueError):
            Trainer(self.model, campaign=True, practice="Regent.minions", only="Regent.minions")
