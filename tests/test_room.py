import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from spirepilot.room import InvalidToken, Refused, Room


def prompt(n, seat):
    return {"id": n, "kind": "event", "seat": seat, "min": 1, "max": 1,
            "player": {"hp": 60, "maxHp": 70}, "choices": [{"op": "event", "name": "OK"}]}


class Script:
    def __init__(self, seats):
        self.frames = [prompt(n, seat) for n, seat in enumerate(seats, 1)]
        self.frames.append({"kind": "done", "id": len(seats)+1, "seat": 1, "detail": {"won": True}})
        self.answers = []
        self.closed = False

    def read(self):
        return self.frames[len(self.answers)]

    def answer(self, frame, picks):
        self.answers.append((frame["seat"], picks))

    def cancel(self):
        pass


class RoomTests(unittest.TestCase):
    def setUp(self):
        self.turns = [1, 2, 3, 1]
        self.runs = []

        @contextmanager
        def game(seed, heroes):
            script = Script(self.turns)
            self.runs.append((seed, heroes, script))
            try:
                yield script
            finally:
                script.closed = True

        self.room = Room(3, "ABC", game, ai_delay=.01)
        self.addCleanup(self.room.close)
        self.host, self.invite = self.room.owner, self.room.invite

    def call(self, token, op, **data):
        return self.room.request(dict(token=token, op=op, **data))

    def join(self, token, name="A", hero="Ironclad", **data):
        return self.call(token, "join", name=name, hero=hero, **data)["token"]

    def wait(self, status="playing", n=1):
        with self.room.cv:
            ready = self.room.cv.wait_for(
                lambda: self.room.status == status and
                (status != "playing" or self.room.frame["id"] == n), 3)
            self.assertTrue(ready, (self.room.status, self.room.error, self.room.frame))

    def act(self, token, n=1, game=1, pick=None):
        return self.call(token, "act", id=n, game=game, pick=[0] if pick is None else pick)

    def start(self):
        self.join(self.host)
        guest = self.join(self.invite, "B", "Silent")
        self.call(self.host, "start")
        self.wait()
        return guest

    def test_invite_does_not_confer_authority(self):
        for token in (None, [], "", "wrong"):
            with self.assertRaises(InvalidToken):
                self.call(token, "state")
        public = self.call(self.invite, "state")
        self.assertIsNone(public["me"])
        self.assertFalse(public["host"])
        self.assertNotIn(self.host, json.dumps(public))
        self.assertEqual(self.call(self.host, "state")["invite"], self.invite)
        self.assertEqual(self.call(self.invite, "state", since=public["view"]), {"unchanged": True})
        with self.assertRaises(Refused):
            self.call(self.host, "start")
        guest = self.join(self.invite)
        self.assertEqual(self.call(guest, "state")["me"], 2)
        with self.assertRaises(Refused):
            self.call(guest, "start")
        self.join(self.invite)
        with self.assertRaisesRegex(Refused, "已满"):
            self.join(self.invite)

    def test_membership_and_ai_setup(self):
        self.join(self.host)
        for bad in (None, [], "", " ", "a\nb", "x"*17):
            with self.assertRaises(Refused):
                self.join(self.invite, bad)
        with self.assertRaises(Refused):
            self.join(self.invite, "Player", "Unknown")
        guest = self.join(self.invite)
        self.assertEqual(guest, self.join(guest, "New", "Silent"))
        with self.assertRaises(Refused):
            self.call(self.host, "configure", seat=2, hero="Defect")
        self.call(self.host, "configure", seat=3, hero="Regent")
        self.call(self.host, "release", seat=2)
        with self.assertRaises(InvalidToken):
            self.call(guest, "state")
        self.call(self.host, "start")
        self.wait()
        self.assertEqual(self.runs[0][:2], ("ABC", "Ironclad,Silent,Regent"))
        self.assertTrue(self.call(self.host, "state")["seats"][1]["bot"])

    def test_server_rejects_stale_wrong_and_invalid_actions(self):
        guest = self.start()
        for token, n, game in ((guest, 1, 1), (self.invite, 1, 1), (self.host, 2, 1),
                               (self.host, True, 1), (self.host, 1, 0), (self.host, 1, True)):
            with self.assertRaises(Refused):
                self.act(token, n, game)
        for bad in ([False], [1], [0, 0], [], "0"):
            with self.assertRaises(ValueError):
                self.act(self.host, pick=bad)
        with self.assertRaises(Refused):
            self.call(guest, "bot", seat=1, enabled=True)
        self.assertIsNone(self.call(self.invite, "state")["frame"])
        self.assertNotIn(guest, json.dumps(self.call(self.host, "state")))
        self.assertEqual(self.runs[0][2].answers, [])

    def test_concurrent_submit_exactly_once_and_restart(self):
        guest = self.start()
        barrier = threading.Barrier(8)

        def submit(_):
            barrier.wait(2)
            try:
                self.act(self.host)
                return True
            except Refused:
                return False

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(submit, range(8))), 1)
        self.wait(n=2)
        self.act(guest, 2)
        self.wait(n=4)
        self.act(self.host, 4)
        self.wait("done")
        old = self.runs[0][2]
        self.assertTrue(old.closed)
        self.assertEqual(old.answers, [(1, [0]), (2, [0]), (3, [0]), (1, [0])])
        self.call(self.host, "restart")
        self.assertEqual(self.call(guest, "state")["me"], 2)
        self.assertEqual(self.call(self.host, "state")["history"], [])
        self.call(self.host, "start")
        self.wait()
        with self.assertRaises(Refused):
            self.act(self.host, game=1)
        self.act(self.host, game=2)
        self.wait(n=2)

    def test_join_mid_turn_preserves_hero_and_disconnect(self):
        guest = self.start()
        with self.assertRaises(Refused):
            self.join(self.invite, seat=2, game=1)
        late = self.join(self.invite, "C", "Regent", seat=3, game=1)
        self.assertEqual(self.call(late, "state")["seats"][2]["hero"], "Defect")
        self.act(self.host)
        self.wait(n=2)
        with self.assertRaises(Refused):
            self.call(self.host, "release", seat=2)
        self.room.seats[1].last_seen -= 20
        self.assertFalse(self.call(self.host, "state")["seats"][1]["online"])
        self.call(self.host, "bot", seat=2, enabled=True)
        self.wait(n=3)
        self.call(guest, "bot", seat=2, enabled=False)
        self.assertTrue(self.call(self.host, "state")["seats"][1]["online"])
        self.call(late, "release", seat=3)
        self.wait(n=4)
        with self.assertRaises(InvalidToken):
            self.call(late, "state")

    def test_human_can_cancel_ai_before_it_acts(self):
        self.room.ai_delay = 20
        guest = self.start()
        self.call(self.host, "bot", seat=1, enabled=True)
        with self.assertRaises(Refused):
            self.act(self.host)
        self.call(self.host, "bot", seat=1, enabled=False)
        self.act(self.host)
        self.wait(n=2)
        self.act(guest, 2)
        self.wait(n=3)
        late = self.join(self.invite, seat=3, game=1)
        self.act(late, 3)
        self.wait(n=4)

    def test_engine_error_is_private_and_recoverable(self):
        self.room.max_steps = 1
        guest = self.start()
        self.act(self.host)
        self.wait("error")
        self.assertIn("上限", self.call(self.host, "state")["error"])
        self.assertEqual(self.call(guest, "state")["error"], "")
        self.call(self.host, "restart")
        self.assertEqual(self.call(self.host, "state")["status"], "lobby")

    def test_close_while_waiting_for_input(self):
        self.start()
        self.room.close()
        self.assertFalse(self.room.thread.is_alive())
        self.assertTrue(self.runs[0][2].closed)
        with self.assertRaises(Refused):
            self.call(self.host, "state")

    def test_portable_save_restores_exact_turn_with_fresh_credentials(self):
        guest = self.start()
        self.act(self.host)
        self.wait(n=2)
        saved = self.call(self.host, "save")
        for secret in (self.host, guest, self.invite):
            self.assertNotIn(secret, json.dumps(saved))
        self.assertEqual(len(saved["moves"]), 1)
        with self.assertRaises(Refused):
            self.call(guest, "save")
        self.room.close()

        self.room = Room(3, "DIFFERENT", self.room.factory)
        self.addCleanup(self.room.close)
        self.host, self.invite = self.room.owner, self.room.invite
        self.join(self.host, "new", "Necrobinder")
        self.call(self.host, "restore", file=saved)
        self.assertEqual(self.call(self.host, "state")["resume"], 1)
        self.assertEqual(self.room.seats[0].hero, "Ironclad")
        new_guest = self.join(self.invite, "B", "Defect", seat=2)
        self.assertEqual(self.room.seats[1].hero, "Silent")
        self.call(self.host, "start")
        self.wait(n=2)
        self.assertEqual(self.call(self.host, "save"), saved)
        self.assertEqual(self.runs[-1][0], "ABC")
        self.assertNotEqual(guest, new_guest)
        with self.assertRaises(InvalidToken):
            self.call(guest, "state")
        self.act(new_guest, 2)
        self.wait(n=4)

    def test_bad_save_and_divergent_decisions_fail_closed(self):
        self.join(self.host)
        raw = {"format": "SpirePilot/1", "heroes": ["Regent"]*3, "seed": "B", "settings": {},
               "current": "a"*24, "moves": [["b"*24, [0]]]}
        for bad in (None, {}, dict(raw, seed="a\n"), dict(raw, heroes=["Regent"]*2),
                    dict(raw, settings={"language": "other"}), dict(raw, moves=[["c"*24, [True]]])):
            with self.assertRaises(Refused):
                self.call(self.host, "restore", file=bad)
        self.call(self.host, "restore", file=raw)
        self.call(self.host, "clear")
        self.assertIsNone(self.call(self.host, "state")["resume"])
        self.call(self.host, "restore", file=raw)
        self.call(self.host, "start")
        self.wait("error")
        self.assertIn("不同", self.call(self.host, "state")["error"])
        self.assertEqual(self.runs[-1][2].answers, [])
