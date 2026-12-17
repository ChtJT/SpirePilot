import io
import unittest
from contextlib import redirect_stdout

from spirepilot.checkpoint import stamp
from spirepilot.client import parse
from spirepilot.policy import choose
from spirepilot.terminal import Terminal


class DivinationTests(unittest.TestCase):
    def setUp(self):
        self.frame = {
            "kind": "sphere", "id": 2, "seat": 1, "floor": 3, "act": 1, "min": 1, "max": 1,
            "player": {"hp": 60, "maxHp": 70, "gold": 50, "block": 0, "deck": []},
            "detail": {"width": 3, "cells": "X???....R", "remaining": 3},
            "choices": [
                {"op": "reveal", "key": "Big", "name": "B1", "area": [1, 3]},
                {"op": "reveal", "key": "Small", "name": "B1", "area": [1]},
                {"op": "reveal", "key": "Small", "name": "C1", "area": [2]},
            ],
        }

    def test_coordinates_cannot_repeat_an_uncovered_cell(self):
        self.assertEqual(parse(self.frame, "b1"), [0])
        self.assertEqual(parse(self.frame, "s B1"), [1])
        with self.assertRaises(ValueError):
            parse(self.frame, "A1")

    def test_board_and_target_area_are_part_of_saved_position(self):
        initial = stamp(self.frame)
        self.frame["detail"]["cells"] = "C???....R"
        self.assertNotEqual(initial, stamp(self.frame))
        saved = stamp(self.frame)
        self.frame["choices"][0]["area"] = [1, 2, 3]
        self.assertNotEqual(saved, stamp(self.frame))

    def test_ai_and_terminal_use_only_the_visible_cells(self):
        self.assertEqual(choose(self.frame), [2])
        self.frame["detail"]["cells"] = "R???....X"
        self.assertEqual(choose(self.frame), [0])
        with redirect_stdout(io.StringIO()) as output:
            Terminal("zh").render(self.frame)
        self.assertIn("R ? ?", output.getvalue())
        self.assertIn("剩余次数 3", output.getvalue())
