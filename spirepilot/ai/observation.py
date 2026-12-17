"""The entire information boundary for policies and training.

No engine reference, random seed, save file, draw order or future event is
accepted by the planner. The deck here is the visible collection of titles.
"""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass


def _keep(row, names):
    return {key: row[key] for key in names if key in row}


_PLAYER = (
    "seat",
    "hero",
    "hp",
    "maxHp",
    "block",
    "gold",
    "energy",
    "stars",
    "deckSize",
    "handSize",
    "draw",
    "discard",
)
_CHOICE = (
    "op",
    "name",
    "key",
    "cost",
    "category",
    "slot",
    "target",
    "ally",
    "stars",
    "previewDamage",
    "previewBlock",
    "cardCost",
    "colorless",
)
_STATS = (
    "Damage",
    "CalculatedDamage",
    "OstyDamage",
    "CalculatedDoom",
    "HitCount",
    "PoisonPower",
    "Block",
    "CalculatedBlock",
    "Cards",
    "StrengthPower",
    "StrengthLoss",
    "WeakPower",
    "DexterityPower",
    "VulnerablePower",
    "Energy",
    "Stars",
    "DoomPower",
    "Forge",
    "Summon",
    "AimPower",
    "CalculatedForge",
    "StarsPerTurn",
    "CalculatedHits",
    "HpLoss",
    "FocusPower",
    "CalculatedCards",
    "StretchPower",
    "BlockForStars",
    "AccuracyPower",
    "BlockNextTurn",
    "AimMultiplier",
)


def visible(frame):
    """Whitelist even nested fields. Card action order and hand slots are public."""
    out = _keep(frame, ("kind", "min", "max", "act", "floor", "seat"))
    out["party"] = [_keep(p, _PLAYER) for p in frame.get("party", ())]
    player = frame.get("player", {})
    out["player"] = _keep(player, _PLAYER)
    out["player"]["deck"] = sorted(player.get("deck", ()))
    for key in ("relics", "potions", "deckIds", "relicIds", "colorlessIds"):
        out["player"][key] = sorted(player.get(key, ()))
    out["player"]["deckTypes"] = _keep(
        player.get("deckTypes", {}), ("Attack", "Skill", "Power", "Curse", "Status")
    )
    out["player"]["orbs"] = list(player.get("orbs", ()))
    out["player"]["pets"] = list(player.get("pets", ()))
    out["player"]["powers"] = [_keep(p, ("key", "amount")) for p in player.get("powers", ())]
    detail = frame.get("detail") or {}
    page = out["detail"] = _keep(
        detail, ("key", "cause", "round", "energy", "stars", "arrows", "arrowSlots")
    )
    if frame["kind"] == "battle":
        page["hand"] = list(detail.get("hand", ()))
        page["enemies"] = []
        for enemy in detail["enemies"]:
            unit = _keep(enemy, ("name", "hp", "block"))
            unit["powers"] = [_keep(p, ("key", "amount")) for p in enemy.get("powers", ())]
            unit["intents"] = [_keep(x, ("type", "damage")) for x in enemy.get("intents") or ()]
            page["enemies"].append(unit)
    elif frame["kind"] == "route":
        page["map"] = [
            dict(_keep(p, ("x", "y", "room")), exits=[(x, y) for x, y in p["exits"]])
            for p in detail.get("map", ())
        ]
    elif frame["kind"] == "sphere":
        page.update(width=detail["width"], cells=list(detail["cells"]))
    elif frame["kind"] == "done":
        page["won"] = bool(detail.get("won"))
    out["choices"] = []
    for a in frame.get("choices", ()):
        choice = _keep(a, _CHOICE)
        if "stats" in a:
            choice["stats"] = _keep(a["stats"], _STATS)
        if frame["kind"] == "route" and "text" in a:
            choice["text"] = a["text"]  # visible map coordinate
        if "area" in a:
            choice["area"] = list(a["area"])
        out["choices"].append(choice)
    return out


def attack(enemy):
    return sum(max(0, x.get("damage", 0)) for x in enemy["intents"])


@dataclass(frozen=True)
class Observation:
    frame: dict
    # Unordered exchangeable candidates based on public hand/deck history.
    unseen: tuple[dict, ...] = ()
    recycle: tuple[dict, ...] = ()
    intents: tuple[tuple[int, ...], ...] = ()
    remaining: int = 0


class Memory:
    """One observer per seat. Only the game loop writes this object.

    A change in draw/discard counts signals a possible reshuffle. Retention,
    exhaust and generated cards are only partially observed, so an unmatched
    draw gets an unknown prototype, never a lookup in the actual draw pile.
    """

    def __init__(self):
        self.cards = {}
        self.attacks = defaultdict(lambda: deque(maxlen=12))
        self.encounter = None
        self.round = self.draw = self.discard = 0
        self.hand = Counter()
        self.seen = Counter()

    def observe(self, frame):
        public = visible(frame)
        kind = public["kind"]
        for action in public["choices"]:
            if action["op"] == "play" or kind == "reward" and "category" in action:
                self.cards[action["name"]] = _keep(
                    action, ("name", "key", "category", "cost", "stars", "stats")
                )
        if kind != "battle":
            if kind in ("route", "reward", "camp", "store", "treasure"):
                self.encounter = None
            return Observation(public)

        page = public["detail"]
        world = public.get("act"), public.get("floor")
        turn = page["round"]
        fresh = self.encounter != world or turn < self.round
        current = Counter(page["hand"])
        deck = Counter(public["player"]["deck"])
        actor = next((p for p in public["party"] if p["seat"] == public["seat"]), {})
        draw = actor.get("draw", sum((deck - current).values()))
        discard = actor.get("discard", 0)
        if fresh or draw > self.draw or discard < self.discard:
            self.seen = current.copy()
        elif self.round == turn:
            self.seen.update(current - self.hand)
        else:
            # New hand. Leave possible retained cards out of the increment.
            if sum(current.values()) > self.draw and discard < sum(self.hand.values()):
                self.seen = current.copy()
            else:
                self.seen.update(current)
        pool = deck - self.seen
        if sum(pool.values()) < draw:
            # E.g. a generated or retained card invalidated the last estimate.
            pool = deck - current
            self.seen = current.copy()

        def prototypes(bag):
            return tuple(
                self.cards.get(name, {"name": name}) for name in sorted(bag) for _ in range(bag[name])
            )

        unseen = prototypes(pool)
        if draw > len(unseen):
            unseen += ({},) * (draw - len(unseen))
        if not draw:
            unseen = ()
        recycle = prototypes(deck - current - pool) if draw else prototypes(deck - current)
        intents = []
        for enemy in page["enemies"]:
            history = self.attacks[enemy.get("name", "")]
            if fresh or turn != self.round:
                history.append(attack(enemy))
            intents.append(tuple(history))
        self.hand, self.draw, self.discard = current, draw, discard
        self.round, self.encounter = turn, world
        return Observation(public, unseen, recycle, tuple(intents), draw)
