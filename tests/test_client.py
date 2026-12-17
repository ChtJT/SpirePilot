import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from spirepilot.__main__ import replay
from spirepilot.client import Connection, parse, validate
from spirepilot.launch import launch
from spirepilot.policy import choose, pressure
from spirepilot.terminal import plain


class InputTests(unittest.TestCase):
    def setUp(self):
        self.f = {"min": 0, "max": 2, "choices": [{"op": op} for op in ("pick", "end", "leave")]}

    def test_one_based_and_shortcuts(self):
        for text, picks in (("s", []), (" skip ", []), ("E", [1]), ("leave", [2]),
                            ("1, 3", [0, 2]), ("３，１", [2, 0])):
            self.assertEqual(parse(self.f, text), picks)

    def test_bad_selections_never_wrap(self):
        for text in ("", "0", "-1", "4", "1,1", "1,2,3", "1,", "0.1", "2 3"):
            with self.assertRaises(ValueError, msg=text):
                parse(self.f, text)
        for picks in (None, "0", [0.0], [True], [{}], [0, 3]):
            with self.assertRaises(ValueError):
                validate(self.f, picks)
        self.f["min"] = 1
        with self.assertRaises(ValueError):
            parse(self.f, "s")

    def test_both_pipes_drained_and_child_closes(self):
        code = ("import json,sys; print('diagnostic'*40000, file=sys.stderr);"
                "print(json.dumps({'kind':'event','id':4}),flush=True);"
                "print(json.dumps(dict(kind='done',**json.loads(input()))),flush=True)")
        child = subprocess.Popen([sys.executable, "-c", code], text=True, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        conn = Connection(child, timeout=4)
        try:
            self.assertEqual(conn.read()["kind"], "event")
            conn.answer(dict(self.f, id=4), [0])
            self.assertEqual(conn.read(), {"kind": "done", "pick": [0], "id": 4})
            with self.assertRaisesRegex(RuntimeError, "EOF"):
                conn.read()
        finally:
            conn.close()
        self.assertIsNotNone(child.returncode)
        self.assertTrue(all(not t.is_alive() for t in conn.threads))

    def test_timeout_only_when_reading(self):
        child = subprocess.Popen([sys.executable, "-c", "input()"], text=True, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        conn = Connection(child, timeout=.05)
        try:
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                conn.read()
            conn.cancel()
            with self.assertRaisesRegex(RuntimeError, "EOF"):
                conn.read()
        finally:
            conn.close()

    def test_game_icon_tags_do_not_leak_resource_paths(self):
        text = "[gold]Gain[/gold] [img]res://star_icon.png[/img][img]res://regent_energy_icon.png[/img]"
        self.assertEqual(plain(text), "Gain ★⚡")

    def test_replay_does_not_need_install(self):
        frame = dict(kind="done", act=1, floor=9, seat=1, detail={"won": False},
                     choices=[], player=dict(hp=0, maxHp=70, block=0, gold=60, deck=[]))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "run.jsonl"
            path.write_text(json.dumps(dict(seed="TEST", frame=frame, pick=None)), encoding="utf8")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                replay(path, "zh")
            self.assertIn("战败", buffer.getvalue())
            self.assertIn("TEST", buffer.getvalue())

    def test_launcher_validates_number_and_opens_host_only(self):
        with patch("builtins.input", side_effect=["0", "5", "3"]), patch.object(sys, "argv", ["Start"]), \
                patch("subprocess.call", return_value=0) as call, redirect_stdout(io.StringIO()):
            self.assertEqual(launch(), 0)
        call.assert_called_once_with([sys.executable, "-m", "spirepilot", "room", "--seats", "3", "--open"])


class BotTests(unittest.TestCase):
    def frame(self, kind, choices, **detail):
        return {"kind": kind, "choices": choices, "detail": detail, "seat": 1, "min": 1, "max": 1,
                "player": {"hp": 70, "maxHp": 70, "block": 2, "gold": 60, "deck": []}}

    def test_avoids_repeat_damage_on_bridge(self):
        options = [{"key": "event.HOLD_ON_1"}, {"key": "event.OVERCOME"}]
        self.assertEqual(choose(self.frame("event", options, key="SLIPPERY_BRIDGE")), [1])

    def test_block_and_finisher(self):
        opts = [dict(op="play", cost=1, stats={"Block": 5}),
                dict(op="play", cost=1, stats={"Damage": 6}, target=0), dict(op="end")]
        enemy = dict(hp=20, block=0, intents=[dict(damage=9)])
        frame = self.frame("battle", opts, enemies=[enemy])
        self.assertEqual(pressure(frame), 7)
        self.assertEqual(choose(frame), [0])
        enemy["hp"] = 6
        self.assertEqual(choose(frame), [1])

    def test_select_count_and_context(self):
        options = [dict(key="A", stats={"Damage": 15}), dict(key="STRIKE_IRONCLAD"),
                   dict(key="X", stats={"Block": 12})]
        frame = self.frame("select", options, cause="Remove")
        self.assertEqual(choose(frame), [1])
        frame["min"] = frame["max"] = 2
        frame["detail"] = {"cause": "SMITH"}
        self.assertEqual(validate(frame, choose(frame)), [0, 2])

    def test_route_takes_injured_teammate_into_account(self):
        f = self.frame("route", [{"name": "Shop"}, {"name": "RestSite"}])
        f["player"]["gold"] = 150
        self.assertEqual(choose(f), [0])
        f["party"] = [{"hp": 8, "maxHp": 70}]
        self.assertEqual(choose(f), [1])

    def test_budget_planner_does_not_spend_a_card_twice(self):
        first = dict(op="play", cost=1, stats={"Damage": 5}, target=0)
        second = dict(op="play", cost=1, stats={"Damage": 5, "VulnerablePower": 1}, target=0)
        shield = dict(op="play", cost=1, stats={"Block": 6})
        enemy = dict(hp=10, block=0, intents=[dict(damage=10)])
        f = self.frame("battle", [first, shield, second, {"op": "end"}], enemies=[enemy], energy=2)
        self.assertEqual(choose(f), [2])
        f["choices"].pop(2)
        self.assertEqual(choose(f), [1])

    def test_lookahead_reaches_rest_on_an_otherwise_tied_route(self):
        routes = [dict(name="Monster", text="1,1"), dict(name="Monster", text="3,1")]
        nodes = [dict(x=1, y=1, room="Monster", exits=[[0, 2]]),
                 dict(x=3, y=1, room="Monster", exits=[[4, 2]]),
                 dict(x=0, y=2, room="Elite", exits=[]), dict(x=4, y=2, room="RestSite", exits=[])]
        frame = self.frame("route", routes, map=nodes)
        frame["player"]["hp"] = 14
        self.assertEqual(choose(frame), [1])
