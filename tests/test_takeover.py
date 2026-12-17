"""Target the ownership boundary while inference is still running."""

import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from spirepilot.ai import Decision
from spirepilot.ai.team import Squad
from spirepilot.room import Refused, Room
from tests.test_room import Script


class TakeoverTests(unittest.TestCase):
    def setUp(self):
        self.inflight = threading.Event()
        self.complete = threading.Event()
        self.calls = []
        self.game = Script([3, 1])
        self.game.frames[0]["choices"].append({"op": "event", "name": "B"})

        @contextmanager
        def create(seed, roster):
            yield self.game

        class Think(Squad):
            def decide(agent, obs, strategy):
                self.calls.append(strategy)
                if len(self.calls) == 1:
                    self.inflight.set()
                    self.complete.wait(4)
                    return Decision([0])
                return Decision([1])

        self.r = Room(4, "seed", create, agents=Think, ai_delay=0, strategy="hybrid")
        self.addCleanup(self.r.close)
        self.addCleanup(self.complete.set)
        self.r.request(dict(op="join", token=self.r.owner, name="A", hero="Regent"))
        self.r.request(dict(op="start", token=self.r.owner))
        self.assertTrue(self.inflight.wait(2))

    def claim(self):
        return self.r.request(dict(op="join", token=self.r.invite, seat=3, game=1, name="B"))["token"]

    def test_two_guests_race_and_human_does_not_wait_for_search(self):
        def join(i):
            try:
                return self.claim()
            except Refused:
                return None

        with ThreadPoolExecutor(2) as pool:
            owners = [t for t in pool.map(join, range(2)) if t]
        self.assertEqual(len(owners), 1)
        self.r.request(dict(op="act", token=owners[0], game=1, id=1, pick=[1]))
        with self.r.cv:
            self.assertTrue(self.r.cv.wait_for(lambda: self.r.frame["id"] == 2, 1))
        self.assertFalse(self.complete.is_set())
        self.complete.set()
        self.assertEqual(self.game.answers, [(3, [1])])
        self.assertEqual(self.r.history[-1]["name"], "B")

    def test_claim_then_release_cannot_resurrect_old_move(self):
        token = self.claim()
        self.r.request(dict(op="release", token=token, seat=3))
        self.complete.set()
        with self.r.cv:
            self.assertTrue(self.r.cv.wait_for(lambda: self.r.frame["id"] == 2, 1))
        self.assertEqual(self.calls, ["hybrid", "hybrid"])
        self.assertEqual(self.game.answers, [(3, [1])])

    def test_new_strategy_invalidates_old_move(self):
        self.r.request(dict(op="strategy", token=self.r.owner, seat=3, strategy="ppo"))
        self.complete.set()
        with self.r.cv:
            self.assertTrue(self.r.cv.wait_for(lambda: self.r.frame["id"] == 2, 1))
        self.assertEqual(self.calls, ["hybrid", "ppo"])
        self.assertEqual(self.game.answers, [(3, [1])])

    def test_reward_pause_is_private_to_solo_play(self):
        with self.assertRaises(Refused):
            self.r.request(dict(op="bot", token=self.r.owner, seat=1, enabled=True, stopAtReward=True))


class SoloTests(unittest.TestCase):
    def test_reward_is_visible_and_waits_for_manual_input(self):
        game = Script([1, 1, 1])
        game.frames[2].update(kind="reward", min=0, choices=[dict(op="take", key="A", name="A")])

        @contextmanager
        def session(seed, roster):
            yield game

        room = Room(1, "solo", session, strategy="ppo", ai_delay=0.0)
        self.addCleanup(room.close)
        token = room.request(dict(op="join", token=room.owner, name="P1", hero="Regent"))["token"]
        room.request(dict(op="start", token=token))
        with room.cv:
            self.assertTrue(room.cv.wait_for(lambda: room.status == "playing", 2))
        room.request(dict(op="bot", token=token, seat=1, enabled=True, stopAtReward=True))
        with room.cv:
            self.assertTrue(room.cv.wait_for(lambda: room.frame["id"] == 3, 2))
            self.assertIsNone(room.reply)
            self.assertFalse(room.seats[0].bot)
            self.assertFalse(room.seats[0].stop_at_reward)
            self.assertEqual(len(game.answers), 2)
        room.request(dict(op="act", token=token, game=1, id=3, pick=[]))
        with room.cv:
            self.assertTrue(room.cv.wait_for(lambda: room.status == "done", 2))
        self.assertEqual(game.answers, [(1, [0]), (1, [0]), (1, [])])
