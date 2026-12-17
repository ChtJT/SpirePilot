import copy
import json
import os
import unittest

from spirepilot.ai import Decision
from spirepilot.ai.model import Model
from spirepilot.ai.observation import Memory
from spirepilot.ai.search import Worker, problem
from spirepilot.ai.team import Squad
from spirepilot.client import validate
from spirepilot.install import discover
from tests.test_experts import draft


def battle():
    f = draft(hero="Ironclad")
    f["kind"], f["min"] = "battle", 1
    f["player"].update(deck=["B", "A", "D", "C", "B", "A", "C"], deckIds=["Z", "B", "A"])
    f["party"][0].update(draw=4, discard=0, hand=["A", "B", "C"], energy=2)
    f["choices"] = [
        dict(
            op="play", key="A", slot=1, name="A", target=0, cost=1, category="Attack", stats={"Damage": 9}
        ),
        dict(
            op="play", key="A", slot=1, name="A", target=1, cost=1, category="Attack", stats={"Damage": 9}
        ),
        dict(op="play", key="B", slot=2, name="B", cost=1, category="Skill", stats={"Block": 7}),
        dict(
            op="play",
            key="BACKFLIP",
            slot=3,
            name="C",
            cost=1,
            category="Skill",
            stats={"Cards": 1, "Block": 3},
        ),
        dict(op="end", name="End"),
    ]
    f["detail"] = dict(
        hand=["A", "B", "C"],
        round=1,
        energy=2,
        stars=0,
        enemies=[
            dict(name="L", hp=8, block=0, intents=[dict(type="Attack", damage=18)]),
            dict(name="R", hp=30, block=0, intents=[dict(type="Attack", damage=6)]),
        ],
    )
    return f


def job(obs, sims=256):
    m = Model.load()
    return problem(obs, m.policy(m.encode(obs)), sims, m.styles)


class InformationTests(unittest.TestCase):
    def test_observation_noninterference(self):
        first = battle()
        second = copy.deepcopy(first)
        second.update(id=717, seed="secret", rng=[123], future=[0])
        second["player"]["deck"].reverse()
        second["player"]["deckIds"].reverse()
        second["party"][0].update(rng="secret", drawOrder=["secret"])
        second["choices"][0]["stats"]["private"] = "secret"
        second["detail"]["enemies"][0]["intents"][0]["next"] = "secret"
        second["detail"].update(futureHand=["secret"], seed="secret")
        obs1, obs2 = Memory().observe(first), Memory().observe(second)
        self.assertEqual(obs1, obs2)
        self.assertEqual(job(obs1), job(obs2))
        self.assertNotIn("secret", json.dumps(job(obs2)))
        self.assertNotIn("seed", job(obs2))
        self.assertNotIn("deck", job(obs2))

    def test_update_from_observed_hand_and_reshuffle_only(self):
        f = battle()
        memory = Memory()
        obs = memory.observe(f)
        self.assertEqual([i.get("name") for i in obs.unseen], ["A", "B", "C", "D"])
        self.assertNotIn("stats", obs.unseen[-1])
        f["detail"].update(round=2, hand=["A", "C"])
        f["party"][0].update(draw=2, discard=3)
        f["detail"]["enemies"][0]["intents"][0]["damage"] = 7
        obs2 = memory.observe(f)
        self.assertEqual([i.get("name") for i in obs2.unseen], ["B", "D"])
        self.assertEqual(obs2.intents[0], (18, 7))
        self.assertEqual(obs.intents[0], (18,))
        f["party"][0].update(draw=5, discard=0)
        self.assertEqual(len(memory.observe(f).unseen), 5)
        self.assertEqual(len(Memory().observe(f).intents[0]), 1)

    def test_shared_card_slots_and_visible_resources(self):
        frame = battle()
        frame["player"]["pets"] = [4]
        frame["detail"].update(arrows=1, arrowSlots=2)
        frame["choices"][0]["key"] = "HEAVY_SHOT"
        frame["choices"][2]["stats"].update(Stars=2, Summon=4)
        result = job(Memory().observe(frame))
        moves = result["moves"]
        self.assertEqual(moves[0]["slot"], moves[1]["slot"])
        self.assertNotEqual(moves[1]["slot"], moves[2]["slot"])
        self.assertEqual((result["petHp"], result["arrows"], result["arrowSlots"]), (4, 1, 2))
        self.assertEqual((moves[0]["arrow"], moves[2]["gainStars"], moves[2]["summon"]), (1, 2, 4))

    def test_one_worker_no_game_handle_and_per_seat_memory(self):
        class Search:
            calls = 0
            closed = False

            def run(self, job):
                self.calls += 1
                self.job = job
                return Decision([0])

            def close(self):
                self.closed = True

        worker = Search()
        with Squad(Model(), lambda: worker) as bots:
            f = battle()
            one = bots.observe(f)
            self.assertEqual(bots.decide(one, "hybrid").picks, [0])
            f["seat"] = f["party"][0]["seat"] = 2
            f["detail"]["round"] = 2
            two = bots.observe(f)
            self.assertEqual(len(two.intents[0]), 1)
            bots.decide(two, "mcts")
            bots.decide(one, "ppo")
            self.assertEqual(worker.calls, 2)
            self.assertEqual(
                set(worker.job),
                {
                    "simulations",
                    "depth",
                    "hp",
                    "block",
                    "energy",
                    "stars",
                    "arrows",
                    "arrowSlots",
                    "petHp",
                    "team",
                    "enemies",
                    "moves",
                    "bag",
                    "remaining",
                    "recycle",
                    "stream",
                },
            )
        self.assertTrue(worker.closed)


@unittest.skipUnless(os.getenv("SPIREPILOT_INTEGRATION") == "1", "requires installed runtime or SDK")
class WorkerTests(unittest.TestCase):
    def test_search_budget_reveal_reproducibility_and_lethal(self):
        install = discover()
        worker = Worker(install, install.build(search=True))
        self.addCleanup(worker.close)
        frame = battle()
        obs = Memory().observe(frame)
        first = worker.run(job(obs, 2048))
        again = worker.run(job(obs, 2048))
        self.assertEqual(first.visits, again.visits)
        self.assertEqual(first.values, again.values)
        self.assertEqual(sum(first.visits), 2048)
        self.assertLessEqual(first.nodes, 2049)
        self.assertGreater(first.branches, 0)
        self.assertEqual(validate(frame, first.picks), [0])
        self.assertEqual(sum(worker.run(job(obs, 16)).visits), 16)
