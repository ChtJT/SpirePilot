"""Tests use tiny, synthetic public observations. No game installation required."""

import copy
import json
import math
import random
import tempfile
import unittest
from pathlib import Path

from spirepilot.ai.features import ACTIONS, STATE
from spirepilot.ai.model import DEFAULT_MODEL, GATE, HEAD, Model
from spirepilot.ai.observation import Memory
from spirepilot.ai.ppo import (
    Sample,
    Step,
    Trainer,
    clipped_ratio,
    policy_gradient,
    returns,
)
from spirepilot.ai.registry import HEROES, STYLES, registry
from spirepilot.ai.styles import drawn
from spirepilot.ai.team import Squad
from spirepilot.ai.training import rollout
from spirepilot.client import validate

START = ["VENERATE", "FALLING_STAR"] + ["STRIKE_REGENT"] * 4 + ["DEFEND_REGENT"] * 4


def draft(extra=(), options=("PARRY", "RADIATE", "HEIRLOOM_HAMMER"), hero="Regent", colorless=()):
    deck = (START if hero == "Regent" else []) + list(extra)
    return {
        "id": 1,
        "kind": "reward",
        "choices": [dict(op="take", key=k, name=k, category="Skill", cost=1) for k in options],
        "min": 0,
        "max": 1,
        "seat": 1,
        "floor": 5,
        "act": 1,
        "player": dict(
            hp=60, maxHp=70, block=0, deck=deck, deckIds=deck, colorlessIds=list(colorless), hero=hero
        ),
        "party": [dict(hero=hero, seat=1, hp=60, maxHp=70, block=0)],
    }


def observe(*args, **kwargs):
    return Memory().observe(draft(*args, **kwargs))


def weights(model, obs):
    return {e["id"]: e["weight"] for e in model.describe(obs)["experts"]}


class Experts(unittest.TestCase):
    def test_starting_resources_and_offers_do_not_commit(self):
        model = Model.load()
        for hero in HEROES:
            obs = observe(hero=hero)
            w = weights(model, obs)
            self.assertEqual(max(w, key=w.get), hero + ".open")
            self.assertAlmostEqual(sum(w.values()), 1, places=4)
        self.assertEqual(
            weights(model, observe()), weights(model, observe(options=["GLOW", "GLOW", "FURNACE"]))
        )
        self.assertGreater(weights(model, observe())["Regent.open"], 0.6)

    def test_commit_gradually_and_reconsider_after_removal(self):
        m = Model.load()
        memory = Memory()
        cards = ["BULWARK", "FURNACE", "PARRY"]
        rows = [weights(m, memory.observe(draft(cards[:i])))["Regent.forge"] for i in range(4)]
        self.assertEqual(sorted(set(rows)), rows)
        self.assertGreater(rows[-1], 0.5)
        self.assertEqual(weights(m, memory.observe(draft()))["Regent.forge"], rows[0])
        self.assertGreater(
            weights(m, memory.observe(draft(["GLOW", "RADIATE", "GENESIS"])))["Regent.stars"], 0.6
        )

    def test_same_offer_changes_with_owned_cards(self):
        with Squad(Model.load()) as agent:
            for i, keys in enumerate(
                (
                    ["BULWARK", "FURNACE", "PARRY"],
                    ["GLOW", "GENESIS", "RADIATE"],
                    ["QUASAR", "HEIRLOOM_HAMMER", "MANIFEST_AUTHORITY"],
                )
            ):
                obs = observe(keys)
                self.assertEqual(agent.decide(obs, "ppo").picks, [i])
                self.assertEqual(agent.describe(obs)["draft"]["pick"], [i])
            base = observe(["FANCY_A", "FANCY_B"])
            colors = observe(["FANCY_A", "FANCY_B"], colorless=["FANCY_A", "FANCY_B"])
            self.assertGreater(
                weights(agent.model, colors)["Regent.colorless"],
                weights(agent.model, base)["Regent.colorless"],
            )
            self.assertLess(
                weights(agent.model, observe(["GUARDS", "CHARGE", "BEGONE"]))["Regent.colorless"], 0.2
            )

    def test_six_distinct_profiles_and_relic_evidence(self):
        model = Model()
        self.assertEqual(len(HEROES), 6)
        for hero, group in STYLES.items():
            self.assertGreaterEqual(len(group), 4)
            obs = observe(list(sorted(group[1].sources)), hero=hero)
            desc = model.describe(obs)
            self.assertEqual(desc["hero"], hero)
            self.assertTrue(all(e["id"].startswith(hero + ".") for e in desc["experts"]))
            encoded = model.encode(obs)
            self.assertEqual(len(encoded.features[0]), len(ACTIONS))
            self.assertEqual(len(encoded.state), len(STATE))
            for e in encoded.experts:
                self.assertEqual(len(e.features[0]), len(HEAD))
                self.assertEqual(len(e.gate), len(GATE))
        a = draft(hero="Silent")
        a["player"]["relicIds"] = ["WRIST_BLADE"]
        self.assertGreater(weights(model, Memory().observe(a))["Silent.shivs"], 0.2)

    def test_skip_and_select_never_outside_the_mask(self):
        model = Model.load()
        full = draft(["WEAK"] * 10, options=["WEAK"] * 3)
        with Squad(model) as bots:
            self.assertEqual(bots.decide(bots.observe(full), "ppo").picks, [])
            for minimum, maximum in ((1, 1), (0, 0), (2, 3), (0, 3)):
                f = dict(full, min=minimum, max=maximum, kind="select", detail={"cause": "SMITH"})
                for mode in ("heuristic", "ppo", "mcts", "hybrid"):
                    self.assertIsInstance(validate(f, bots.decide(bots.observe(f), mode).picks), list)

    def test_avoid_counting_created_cards_as_draw(self):
        self.assertEqual(drawn({"key": "BLADE_DANCE", "stats": {"Cards": 3}}), 0)
        self.assertEqual(drawn({"key": "BACKFLIP", "stats": {"Cards": 2}}), 2)


class TrainingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "candidate.json"
        self.base = Model()
        self.encoded = self.base.encode(observe(["BULWARK", "PARRY", "FURNACE"]))

    def test_exact_gae_bootstrap_and_clipping(self):
        step = Step(self.encoded, 0, 0, 1.0, 2.0)
        self.assertEqual([s.advantage for s in returns([step, step], gamma=1, lam=1)], [3.0, 1.0])
        self.assertEqual(returns([step], bootstrap=2.0, gamma=0.5)[0].target, 3.0)
        self.assertEqual(clipped_ratio(1.4, 2.0, 0.2), 0)
        self.assertEqual(clipped_ratio(0.5, -2.0, 0.2), 0)
        self.assertEqual(clipped_ratio(1.4, -2.0, 0.2), -2.8)
        self.assertEqual(clipped_ratio(0.5, 2.0, 0.2), 1.0)

    def test_router_and_expert_gradient_by_finite_differences(self):
        m, obs = self.base, self.encoded
        grad = {k: [0.0] * len(v) for k, v in m.params.items()}
        policy_gradient(obs, m.forward(obs), 0, 0.8, 0.04, grad)

        def objective(key, j, epsilon):
            values = list(m.params[key])
            values[j] += epsilon
            params = dict(m.params, **{key: tuple(values)})
            p = Model(m.styles, params).policy(obs)
            return 0.8 * math.log(p[0]) - 0.04 * sum(x * math.log(x) for x in p)

        for key in ("actor", "Regent.forge", "Regent.open", "Regent.stars"):
            for j, x in enumerate(grad[key]):
                numeric = (objective(key, j, 1e-5) - objective(key, j, -1e-5)) / 2e-5
                self.assertAlmostEqual(x, numeric, places=7, msg=(key, j))
        self.assertTrue(any(grad["Regent.forge"][: len(GATE)]))
        self.assertTrue(any(grad["Regent.forge"][len(GATE) :]))

    def test_extend_and_freeze_all_other_parameters(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "regent-dual.json"
        m = Model.load().extend(example)
        obs = m.encode(observe(["BIG_BANG", "RADIATE", "GLOW"]))
        sample = Sample(Step(obs, 1, math.log(m.policy(obs)[1]), 0, 1), 1, 1)
        trainer = Trainer(m, only="Regent.dual")
        trainer.update([sample], random.Random(0), epochs=1)
        self.assertEqual([k for k, v in m.params.items() if trainer.model.params[k] != v], ["Regent.dual"])
        trainer.model.save(self.file, optimizer=trainer.state())
        saved, _, opt = Model.read(self.file)
        resumed = Trainer(saved, opt, only="Regent.dual")
        for t in (trainer, resumed):
            t.update([sample], random.Random(0), epochs=2)
        self.assertEqual(resumed.model.params, trainer.model.params)
        self.assertEqual(resumed.state(), trainer.state())
        with self.assertRaises(ValueError):
            saved.extend(example)

    def test_unknown_ids_and_invalid_weights_are_rejected(self):
        for row in (
            {"id": "Other.a", "label": "测试", "sources": ["A"]},
            {"id": "Regent.a", "label": "测试", "sources": ["--cmd"]},
            {"id": "Regent.a", "label": "测试", "source": []},
            {"id": "Regent.open", "label": "测试", "payoffs": ["A"]},
        ):
            with self.assertRaises(ValueError):
                registry([row], STYLES)
        record = json.loads(DEFAULT_MODEL.read_text(encoding="utf8"))
        for error in ("wrong", "nonfinite", "missing"):
            bad = copy.deepcopy(record)
            if error == "wrong":
                bad["features"] = "invalid"
            elif error == "missing":
                del bad["params"]["Regent.forge"]
            else:
                bad["params"]["critic"][0] = float("inf")
            self.file.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                Model.load(self.file)

    def test_rollout_advances_once_and_stops_at_horizon(self):
        class Forward:
            index = reads = 0

            def read(self):
                self.reads += 1
                row = draft()
                if self.index == 3:
                    row.update(kind="done", detail={"won": True})
                return row

            def answer(self, frame, picks):
                validate(frame, picks)
                self.index += 1

        engine = Forward()
        model = Model.load()
        trial = rollout(engine, model, random.Random(5), 2)
        self.assertEqual((trial.result, len(trial.steps), engine.reads, engine.index), ("limit", 2, 3, 2))
        self.assertEqual(trial.bootstrap, model.value(model.encode(observe())))
        engine = Forward()
        trial = rollout(engine, model, random.Random(5), 4)
        self.assertEqual((trial.result, engine.reads, engine.index, trial.bootstrap), ("win", 4, 3, 0))
