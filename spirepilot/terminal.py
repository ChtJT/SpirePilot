"""Render protocol frames. Human input is one-based, wire selections are zero-based."""

import re
import sys
from collections import Counter

from .client import parse
from .policy import pressure

ZH = {
    "route": "选择路线", "battle": "战斗", "camp": "休息处", "store": "商店",
    "event": "事件", "select": "选牌", "reward": "奖励", "treasure": "宝箱",
    "done": "结算", "Monster": "普通战斗", "Elite": "精英战", "Boss": "首领",
    "RestSite": "休息处", "Shop": "商店", "Unknown": "未知", "Treasure": "宝箱",
    "HEAL": "休息回血", "SMITH": "升级卡牌", "End turn": "结束回合",
    "Leave": "离开", "Remove": "移除卡牌", "Attack": "攻击", "Buff": "增益",
    "StatusCard": "添加状态牌", "MultiAttack": "多段攻击", "MEND": "治疗队友",
    "sphere": "水晶球",
    "Debuff": "减益", "Defend": "格挡", "Summon": "召唤", "Sleep": "睡眠",
}


def plain(text):
    def icon(match):
        path = match.group(1)
        if path.endswith("/star_icon.png"):
            return "★"
        if path.endswith("_energy_icon.png"):
            return "⚡"
        return "◇"

    clean = re.sub(r"\[img[^\]]*\]([^\[]*)\[/img\]", icon, text or "")
    return " ".join(re.sub(r"\[/?[A-Za-z0-9_#=.-]+\]", "", clean).split())


class Terminal:
    def __init__(self, language):
        self.zh = language == "zh"
        self.last_map = None

    def label(self, key):
        return ZH.get(key, key) if self.zh else key

    def render(self, frame):
        kind, player = frame["kind"], frame["player"]
        detail = frame.get("detail", {})
        location = f"第 {frame['act']} 幕 · {frame['floor']} 层" if self.zh else f"Act {frame['act']} · Floor {frame['floor']}"
        title = f"{location}  /  {self.label(kind)}"
        if kind == "done":
            victory = detail["won"]
            title += (" · 胜利" if victory else " · 战败") if self.zh else (" · Victory" if victory else " · Defeat")
        if kind == "route":
            self.last_map = detail
        if kind == "event":
            title += " · " + detail["name"]
        print("\n" + title)
        print("─" * 58)
        print(f"HP {player['hp']}/{player['maxHp']}   " +
              (f"格挡 {player['block']}   金币 {player['gold']}   牌组 {len(player['deck'])}" if self.zh else
               f"Block {player['block']}   Gold {player['gold']}   Deck {len(player['deck'])}"))
        if vote := detail.get("vote"):
            if vote["total"] == 1:
                print(("领队 P%d 确认团队行动" if self.zh else "Leader P%d confirms the team action") % vote["leader"])
            else:
                print(("团队投票 %d/%d · 领队 P%d 优先打破平票" if self.zh else
                       "Team vote %d/%d · leader P%d has tie priority") %
                      (vote["number"], vote["total"], vote["leader"]))
        if kind == "event" and detail.get("text"):
            print(plain(detail["text"]))
        if kind == "sphere":
            width, cells = detail["width"], detail["cells"]
            print(("剩余次数 " if self.zh else "Uses left ") + str(detail["remaining"]))
            print("    " + " ".join(chr(65 + i) for i in range(width)))
            for start in range(0, len(cells), width):
                print(f"{1 + start // width:>2}  " + " ".join(cells[start:start + width]))
            print("? 迷雾  R 遗物  C 选牌  P 药水  G 金币  X 诅咒" if self.zh else
                  "? Fog  R Relic  C Card  P Potion  G Gold  X Curse")
            return
        if kind == "battle":
            values = detail["round"], detail["energy"], detail["stars"], pressure(frame)
            print(("回合 %d   能量 %d   星能 %d   未格挡攻击 %d" if self.zh else
                   "Round %d   Energy %d   Stars %d   Unblocked %d") % values)
            if "arrows" in detail:
                print(("箭矢" if self.zh else "Arrows"), f"{detail['arrows']}/{detail['arrowSlots']}")
            for n, enemy in enumerate(detail["enemies"], 1):
                intents = " ".join(self.label(it["type"]) + (f" {it['damage']}" if it["damage"] else "")
                                   for it in enemy.get("intents", []))
                print(f"  #{n} {enemy['name']}   HP {enemy['hp']}   {self.label('Defend')} {enemy['block']}   {intents}")
            print(("手牌  " if self.zh else "Hand  ") + " · ".join(detail["hand"]))
        for i, item in enumerate(frame["choices"], 1):
            text = self.label(item["name"])
            if item["op"] == "potion":
                text = ("药水 " if self.zh else "Potion ") + text
            if "cost" in item:
                unit = "G" if kind == "store" else "E"
                text += f" ({item['cost']}{unit})"
            if "stars" in item:
                text += f" ★{item['stars']}"
            if "slot" in item:
                text += (" · 手牌 " if self.zh else " · Slot ") + str(item["slot"])
            if "target" in item:
                text += f" → #{item['target'] + 1}"
            if "ally" in item:
                text += f" → P{item['ally']}"
            if "previewDamage" in item:
                text += (" · 预览伤害 %d" if self.zh else " · damage preview %d") % item["previewDamage"]
            if "previewBlock" in item:
                text += (" · 预览格挡 %d" if self.zh else " · block preview %d") % item["previewBlock"]
            print(f"  {i:>2}  {text}   {plain(item.get('text'))}".rstrip())

    def ask(self, frame):
        self.render(frame)
        hint = "编号" if self.zh else "Choose"
        if frame["max"] > 1:
            hint += f" {frame['min']}–{frame['max']} (1,3)"
        if frame["min"] == 0:
            hint += " · s"
        if frame["kind"] == "sphere":
            hint = "范围 F6 · 单格 s F6" if self.zh else "Area F6 · Single cell s F6"
        if frame["kind"] == "battle":
            hint += " · e"
        while True:
            raw = input(f"{hint}  [?] › ").strip().lower()
            if raw in ("quit", "q"):
                raise EOFError
            if raw in ("help", "?"):
                print("输入动作编号，多选用逗号分隔。e 结束回合，s 跳过，q 退出。" if self.zh else
                      "Enter choice numbers separated by commas. e ends turn, s skips, q quits.")
                print("deck · relics · potions · party · map · show")
            elif raw == "party":
                for member in frame["party"]:
                    print(f"P{member['seat']}  {member['hero']}  HP {member['hp']}/{member['maxHp']}"
                          f"  {member['gold']} G  " + " · ".join(member.get("hand", [])))
            elif raw in ("deck", "relics", "potions"):
                print(" · ".join(f"{name} ×{count}" for name, count in Counter(frame["player"][raw]).items()) or "—")
            elif raw == "show":
                self.render(frame)
            elif raw == "map":
                self.show_map()
            else:
                try:
                    return parse(frame, raw)
                except ValueError as exc:
                    print(exc, file=sys.stderr)

    def show_map(self):
        if not self.last_map:
            print("暂无路线" if self.zh else "No route yet")
            return
        for node in sorted(self.last_map["map"], key=lambda n: (n["y"], n["x"])):
            exits = ", ".join(f"({x},{y})" for x, y in node["exits"])
            print(f"({node['x']},{node['y']}) {self.label(node['room'])} → {exits or '—'}")
