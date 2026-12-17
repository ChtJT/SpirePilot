"""Host-only portable checkpoints. No game text, player names or credentials."""

import hashlib
import json
import re
from dataclasses import dataclass

from .client import validate


class Refused(ValueError):
    """A request conflicts with the room or the checkpoint's requirements."""


def stamp(frame):
    """Fingerprint decision order and visible game state, excluding cosmetic text."""
    choices = [[o.get(field) for field in ("op", "key", "name", "slot", "target", "ally", "cost", "stars")]
               + [o.get("text") if o["op"] == "move" else None] for o in frame["choices"]]
    detail = frame.get("detail", {})
    state = [frame["kind"], frame["seat"], frame.get("floor"), frame.get("act"), frame["min"],
             frame["max"], frame.get("party"), choices, detail.get("key"), detail.get("round"),
             detail.get("enemies")]
    if frame["kind"] == "sphere":
        state.extend([detail["cells"], detail["remaining"], [o["area"] for o in frame["choices"]]])
    wire = json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(wire).hexdigest()[:24]


@dataclass(frozen=True)
class Checkpoint:
    seed: str
    heroes: tuple
    moves: tuple
    current: str

    def export(self, settings):
        return {"format": "SpirePilot/1", "settings": dict(settings), "seed": self.seed,
                "heroes": list(self.heroes), "current": self.current,
                "moves": [[state, list(picks)] for state, picks in self.moves]}

    @classmethod
    def load(cls, raw, settings, size, heroes, limit):
        def digest(value):
            return isinstance(value, str) and re.fullmatch("[0-9a-f]{24}", value)

        if not isinstance(raw, dict) or raw.get("format") != "SpirePilot/1":
            raise Refused("请选择 SpirePilot 的进度文件")
        if raw.get("settings") != settings:
            raise Refused("游戏版本、语言或进阶等级与本房间不同")
        roster, seed, moves = raw.get("heroes"), raw.get("seed"), raw.get("moves")
        if not isinstance(roster, list) or len(roster) != size or any(h not in heroes for h in roster):
            raise Refused("请按保存时的人数开房，并检查角色列表")
        if not isinstance(seed, str) or not 1 <= len(seed) <= 128 or not seed.isprintable():
            raise Refused("进度文件的种子无效")
        if not isinstance(moves, list) or len(moves) >= limit or not digest(raw.get("current")):
            raise Refused("进度已损坏或超过本房间步数上限")
        rows = []
        for row in moves:
            if (not isinstance(row, list) or len(row) != 2 or not digest(row[0])
                    or not isinstance(row[1], list) or any(type(i) is not int or i < 0 for i in row[1])):
                raise Refused("进度文件的操作记录无效")
            rows.append((row[0], tuple(row[1])))
        return cls(seed, tuple(roster), tuple(rows), raw["current"])

    def replay(self, engine, cancelled):
        for i, (before, picks) in enumerate(self.moves, 1):
            if cancelled():
                return
            frame = engine.read()
            if frame["kind"] == "done" or stamp(frame) != before:
                raise Refused(f"第 {i} 步与保存的局面不同，已停止恢复")
            engine.answer(frame, validate(frame, list(picks)))
