"""Opt in with SPIREPILOT_INTEGRATION=1. Uses local Steam files read-only."""

import os
import unittest

from spirepilot.client import connect, validate
from spirepilot.install import discover, release
from spirepilot.policy import choose
from spirepilot.room import HEROES


@unittest.skipUnless(os.getenv("SPIREPILOT_INTEGRATION") == "1", "requires an installed game")
class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install = discover()
        cls.host = cls.install.build()

    def engine(self, heroes, seed="test", lang="zh"):
        return connect(self.install, self.host, seed, heroes, 0, lang)

    def test_beta_solo_deck_and_sixth_role(self):
        with self.engine("Fool", "SOLO-ARROWS") as run:
            for _ in range(100):
                f = run.read()
                self.assertEqual(len(f["party"]), 1)
                self.assertEqual(f["player"]["hero"], "Fool")
                self.assertEqual(sorted(f["player"]["deckIds"]), f["player"]["deckIds"])
                if f["kind"] == "battle":
                    self.assertGreater(f["detail"]["arrowSlots"], 0)
                    self.assertLessEqual(f["detail"]["arrows"], f["detail"]["arrowSlots"])
                    self.assertNotIn("drawPile", f["player"])
                    return
                run.answer(f, choose(f))
        self.fail("No battle reached")

    def test_all_sizes_share_combat_with_independent_hands(self):
        for size in range(1, 5):
            with self.subTest(size=size), self.engine(",".join(HEROES[:size])) as run:
                first_round = set()
                kinds = set()
                for index in range(1, 121):
                    f = run.read()
                    self.assertEqual(index, f["id"])
                    self.assertEqual(len(f["party"]), size)
                    kinds.add(f["kind"])
                    self.assertNotEqual(f["kind"], "done")
                    if f["kind"] == "battle":
                        self.assertTrue(f["detail"]["enemies"])
                        own = f["party"][f["seat"] - 1]
                        self.assertEqual(f["detail"]["hand"], own["hand"])
                        self.assertEqual(own["hp"], f["player"]["hp"])
                        self.assertEqual(f["detail"]["energy"], own["energy"])
                        self.assertEqual([m["hero"] for m in f["party"]], list(HEROES[:size]))
                        self.assertEqual([m["seat"] for m in f["party"]], list(range(1, size+1)))
                        first_round.add(f["seat"])
                        if len(first_round) == size:
                            break
                    run.answer(f, choose(f))
                self.assertEqual(first_round, set(range(1, size+1)))
                self.assertTrue({"event", "route", "battle"} <= kinds)

    def test_managed_host_rejects_stale_turn_then_keeps_waiting(self):
        with self.engine("Ironclad,Silent", lang="en") as run:
            first = run.read()
            run.process.stdin.write('{"id":0,"pick":[0]}\n')
            run.process.stdin.flush()
            with self.assertRaisesRegex(RuntimeError, "Rejected"):
                run.read()
            run.answer(first, choose(first))
            self.assertEqual(run.read()["id"], first["id"] + 1)

    def test_regression_multi_seat_run_reaches_result(self):
        with self.engine("Defect,Ironclad,Silent", "family") as run:
            for _ in range(2400):
                f = run.read()
                if f["kind"] == "done":
                    self.assertIs(type(f["detail"]["won"]), bool)
                    self.assertGreater(f["floor"], 1)
                    return
                run.answer(f, validate(f, choose(f)))
        self.fail("No terminal result")

    def test_replay_checkpoint_in_a_new_process(self):
        from spirepilot.checkpoint import Checkpoint, stamp
        heroes = "Ironclad,Silent,Defect"
        moves = []
        with self.engine(heroes) as first:
            for _ in range(60):
                frame = first.read()
                picks = choose(frame)
                moves.append((stamp(frame), tuple(picks)))
                first.answer(frame, picks)
            saved = Checkpoint("test", tuple(heroes.split(",")), tuple(moves), stamp(first.read()))
        with self.engine(heroes) as second:
            saved.replay(second, lambda: False)
            self.assertEqual(stamp(second.read()), saved.current)

    def test_ancient_before_act_two_route(self):
        # The map transition itself does not visit the starting room after act 1.
        with self.engine("Ironclad", "test") as run:
            for _ in range(800):
                f = run.read()
                if f["act"] == 2:
                    self.assertEqual(f["kind"], "event")
                    self.assertTrue(f["detail"]["key"])
                    self.assertEqual(f["player"]["hp"], f["player"]["maxHp"])
                    return
                self.assertNotEqual(f["kind"], "done")
                run.answer(f, choose(f))
        self.fail("Did not reach the second act")

    def test_shared_event_collects_each_seats_vote(self):
        votes = []
        with self.engine("Ironclad,Silent", "test") as run:
            for _ in range(450):
                f = run.read()
                vote = f.get("detail", {}).get("vote")
                if vote and vote["total"] == 2:
                    votes.append(f["seat"])
                    self.assertEqual(vote["number"], len(votes))
                    self.assertEqual(vote["leader"], votes[0])
                    run.answer(f, [len(votes) - 1])
                elif votes:
                    self.assertEqual(sorted(votes), [1, 2])
                    return
                elif f["kind"] == "route":
                    pick = next(([i] for i, a in enumerate(f["choices"]) if a["name"] == "Unknown"), choose(f))
                    run.answer(f, pick)
                else:
                    self.assertNotEqual(f["kind"], "done")
                    run.answer(f, choose(f))
        self.fail("No team ballot reached")

    def test_each_player_gets_a_fresh_divination_board(self):
        remaining = {}
        with self.engine("Ironclad,Silent", "snow") as run:
            for _ in range(1600):
                f = run.read()
                self.assertNotEqual(f["kind"], "done")
                d = f.get("detail", {})
                if f["kind"] == "sphere":
                    seat = f["seat"]
                    if seat in remaining:
                        self.assertEqual(d["remaining"], remaining[seat] - 1)
                    else:
                        self.assertEqual(set(d["cells"]), {".", "?"})
                    remaining[seat] = d["remaining"]
                    for action in f["choices"]:
                        self.assertTrue(action["area"])
                        self.assertTrue(all(d["cells"][k] == "?" for k in action["area"]))
                elif remaining == {1: 1, 2: 1} and f["kind"] == "route":
                    return
                if f["kind"] == "route":
                    pick = next(([i] for i, a in enumerate(f["choices"]) if a["name"] == "Unknown"), choose(f))
                else:
                    pick = choose(f)
                run.answer(f, pick)
        self.fail("Did not finish both boards")

    def test_end_of_turn_choices_belong_to_the_card_owner(self):
        # On this route a late encounter gives every hero a separate choice
        # during end-turn cleanup, while the active engine identity is P1.
        party = "Regent,Ironclad,Silent,Necrobinder"
        owners = []
        # 0.115 changed which encounters this route reaches.
        seed = "dance" if release(self.install.data) == "v0.113.1" else "wind34"
        with self.engine(party, seed) as run:
            for _ in range(2200):
                frame = run.read()
                if frame["kind"] == "select" and frame.get("detail", {}).get("cause") == "End turn":
                    owners.append(frame["seat"])
                    if len(owners) == 4:
                        self.assertEqual(owners, [1, 2, 3, 4])
                        return
                self.assertNotEqual(frame["kind"], "done")
                run.answer(frame, choose(frame))
        self.fail("No group selection reached")
