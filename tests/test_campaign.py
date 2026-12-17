import math
import random
import unittest

from spirepilot.ai import Decision
from spirepilot.ai.evaluate import combine
from spirepilot.ai.model import Model
from spirepilot.ai.ppo import Step, Trainer, returns
from spirepilot.ai.registry import HEROES
from spirepilot.ai.team import Squad
from spirepilot.ai.training import climb
from tests.test_experts import draft, observe
from tests.test_search import battle


class CampaignTests(unittest.TestCase):
    def test_full_health_does_not_spend_a_camp_on_healing(self):
        for h in HEROES:
            f = draft(hero=h)
            f.update(kind="camp", min=1, choices=[dict(name=n, op="camp") for n in ("HEAL", "SMITH")])
            f["player"]["hp"] = f["player"]["maxHp"]
            with Squad(Model.load()) as squad:
                self.assertEqual(squad.decide(squad.observe(f), "hybrid").picks, [1], h)

    def test_only_selected_hero_campaign_changes(self):
        base = Model.load()
        sample = base.encode(observe(["GLOW", "GENESIS"]))
        step = Step(sample, 1, math.log(base.policy(sample)[1]), base.value(sample, True), 1.0)
        learner = Trainer(base, campaign=True)
        learner.update(returns([step]), random.Random(2), epochs=1)
        self.assertEqual(
            set(k for k in base.params if base.params[k] != learner.model.params[k]),
            {"run/Regent", "run/value"},
        )
        frame = battle()
        frame["player"]["hero"] = "Regent"
        obs = Squad().observe(frame)
        self.assertEqual(base.policy(base.encode(obs)), learner.model.policy(learner.model.encode(obs)))

    def test_search_actions_are_transitions_not_policy_samples(self):
        class Forward:
            rows = [
                draft(),
                battle(),
                dict(draft(["GLOW"]), floor=6),
                dict(draft(), floor=7, kind="done", detail=dict(won=True)),
            ]
            n = 0

            def read(self):
                return self.rows[self.n]

            def answer(self, frame, reply):
                self.n += 1

        class Worker:
            def run(self, request):
                return Decision([0], request["simulations"])

            def close(self):
                pass

        engine = Forward()
        with Squad(Model(), Worker, 64) as bots:
            ep = climb(engine, bots, random.Random(42), 10)
        self.assertEqual((len(ep.steps), ep.interactions, ep.simulations, ep.result), (2, 3, 64, "win"))
        self.assertTrue(all(step.observation.campaign for step in ep.steps))
        self.assertEqual(ep.bootstrap, 0)

    def test_merge_uses_matched_results_and_keeps_experts(self):
        m = Model.load()
        c = Model(m.styles, m.params)
        c.params["run/Regent"] = (1.0,) * len(c.params["run/Regent"])
        rows = [
            dict(
                seed="test",
                strategy=key,
                hero=h,
                result="loss",
                floor=5 + int(key == "next" and h == "Regent"),
            )
            for key in ("base", "next")
            for h in HEROES
        ]
        modes = dict(base=m, next=c)
        model, chosen = combine(modes, rows)
        self.assertEqual(model.params, c.params)
        self.assertEqual(chosen["Regent"], "next")
        self.assertEqual(chosen["Fool"], "base")
        with self.assertRaises(ValueError):
            combine(modes, rows[:-1])
        c.params["actor"] = (0.0,) * len(c.params["actor"])
        with self.assertRaises(ValueError):
            combine(modes, rows)
