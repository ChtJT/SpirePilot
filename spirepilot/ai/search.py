"""Translate an observation into the standalone search worker's numeric protocol."""

import hashlib
import json
import subprocess

from ..client import Connection
from ..policy import _battle, _damage, _guard
from . import Decision
from .observation import attack
from .styles import Profile, drawn

SHOTS = frozenset(
    """FOOLISH_SHOT QUICK_SHOT TWIN_SHOT HEAVY_SHOT BLOSSOM_SHOT
    HOBBLING_SHOT SKY_SHOT RAIN_SHOT MELODIC_SHOT TRICK_SHOT REPEAT_SHOT""".split()
)


def _move(a, *, slot=0, prior=0.0, profile=None, symbol=0):
    stats = a.get("stats", {})
    op = a.get("op", "future")
    kind = {"end": 2, "potion": 1}.get(op, 0)
    damage, guard = _damage(stats), _guard(stats)
    doom = max(stats.get("DoomPower", 0), stats.get("CalculatedDoom", 0))
    if "CalculatedDoom" in stats:
        damage = _damage({k: v for k, v in stats.items() if k != "CalculatedDoom"})
    if "CalculatedHits" in stats and "HitCount" not in stats:
        damage *= max(1, stats["CalculatedHits"])
    cost = max(0, a.get("cost", 1 if not kind else 0))
    target = a.get("target", -1)
    utility = 0.0
    if op == "future":
        if "category" not in a:
            # Neutral estimate for a title whose effects haven't been observed.
            damage, guard = 3, 2
        if damage or doom:
            target = -2  # expand to the currently alive targets on reveal
    if profile and op == "play":
        utility += profile.play_bonus(a) * 3.5
        if a.get("ally", profile.frame["seat"]) != profile.frame["seat"]:
            ally = profile.frame["party"][a["ally"] - 1]
            utility += min(guard, max(0, profile.danger - ally["block"]))
            guard = 0
        if stats.get("HpLoss", 0) > 0:
            utility -= min(10, stats["HpLoss"])
    if profile and op == "potion":
        # A legal potion has no generic damage preview. Value emergencies and
        # protect scarce consumables outside of them, without fabricating hits.
        value = _battle(profile.frame, a)
        utility = -6.0 if value < 0 else (7.0 if value >= 75 else 2.0)
    if a.get("category") == "Power":
        utility += 3.2
    if not kind and not (damage or guard or stats or utility):
        utility += 1.25
    result = dict(
        slot=slot,
        target=target,
        kind=kind,
        cost=cost,
        stars=max(0, a.get("stars", 0)),
        damage=max(0, damage),
        guard=max(0, guard),
        draw=drawn(a),
        gain=max(0, stats.get("Energy", 0))
        if a.get("key") in ("OFFERING", "ADRENALINE", "BLOODLETTING", "TURBO", "BIG_BANG")
        else 0,
        weak=max(0, stats.get("WeakPower", 0)),
        vulnerable=max(0, stats.get("VulnerablePower", 0)),
        strength=max(0, stats.get("StrengthPower", 0)),
        reduce=max(0, stats.get("StrengthLoss", 0)),
        utility=round(utility, 3),
        prior=round(prior, 8),
        symbol=symbol,
    )
    extra = {
        "gainStars": stats.get("Stars", 0),
        "arrow": int(a.get("key") in SHOTS),
        "summon": stats.get("Summon", 0),
        "nextBlock": stats.get("BlockNextTurn", 0),
        "doom": doom,
    }
    result.update((k, v) for k, v in extra.items() if v > 0)
    return result


def problem(observation, priors, simulations, styles, depth=10):
    f = observation.frame
    p, page = f["player"], f["detail"]
    enemies = [
        dict(hp=e["hp"], block=e["block"], intent=attack(e), history=list(history))
        for e, history in zip(page["enemies"], observation.intents)
    ]
    for row, enemy in zip(enemies, page["enemies"]):
        for power in enemy.get("powers", ()):
            if power.get("key") == "DOOM_POWER":
                row["doom"] = power.get("amount", 0)
    profile = Profile(f, styles)
    slots, moves, hand = {}, [], {}
    for i, (a, prob) in enumerate(zip(f["choices"], priors)):
        # Target alternatives for one card spend the same physical slot.
        source = (a["op"], a.get("slot", a.get("key", i)))
        if a["op"] == "play":
            hand[a.get("slot", i + 1)] = {
                k: v for k, v in a.items() if k in ("name", "key", "category", "stats", "cost", "stars")
            }
        moves.append(_move(a, slot=slots.setdefault(source, len(slots)), prior=prob, profile=profile))
    symbols = {}

    def prototype(a):
        # Only the identity of a REVEALED sample can distinguish child histories.
        ident = a.get("name", ""), a.get("key", ""), a.get("cost")
        return _move(a, symbol=symbols.setdefault(ident, len(symbols) + 1))

    bag = [prototype(a) for a in observation.unseen]
    recycle = [prototype(a) for a in observation.recycle]
    recycle.extend(prototype(hand.get(i, {"name": name})) for i, name in enumerate(page["hand"], 1))
    request = dict(
        simulations=simulations,
        depth=depth,
        hp=p["hp"],
        block=p["block"],
        energy=page.get("energy", 0),
        stars=page.get("stars", 0),
        arrows=page.get("arrows", 0),
        arrowSlots=page.get("arrowSlots", 0),
        petHp=sum(max(0, hp) for hp in p.get("pets", ())),
        team=len(f["party"]) or 1,
        enemies=enemies,
        moves=moves,
        bag=bag,
        remaining=observation.remaining,
        recycle=recycle,
    )
    # Keep samples reproducible for the same public situation. This RNG is
    # independent of both the engine and the chosen search budget.
    key = json.dumps([enemies, moves, bag, recycle], separators=(",", ":")).encode()
    request["stream"] = int.from_bytes(hashlib.blake2s(key, digest_size=4).digest(), "big")
    return request


class Worker:
    """A process shared by all decisions of one evaluator, never by concurrent users."""

    def __init__(self, install, assembly):
        env = install.environment()
        env["DOTNET_TieredCompilation"] = "0"
        child = subprocess.Popen(
            install.command(assembly),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf8",
            errors="replace",
        )
        self.pipe = Connection(child, timeout=4)

    def run(self, job):
        self.pipe.process.stdin.write(json.dumps(job, separators=(",", ":")) + "\n")
        self.pipe.process.stdin.flush()
        response = self.pipe.read()
        visits, values = response["visits"], response["values"]
        if len(visits) != len(job["moves"]) or sum(visits) != job["simulations"]:
            raise ValueError("搜索结果与请求不符")
        index = max(range(len(visits)), key=lambda i: (visits[i], values[i], job["moves"][i]["prior"]))
        return Decision(
            [index],
            sum(visits),
            response["nodes"],
            response["elapsedMs"],
            tuple(visits),
            tuple(values),
            response["branches"],
        )

    def close(self):
        self.pipe.close()
