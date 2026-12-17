"""Shared features for the masked actor, value function and search prior."""

import math
import re
from dataclasses import dataclass

from ..policy import _battle, _damage, _guard, _quality
from .observation import attack
from .prior import initial_choice
from .registry import STYLES
from .styles import Profile, drawn

PHASES = ("battle", "reward", "route", "event", "camp", "store", "treasure", "select")
STATE = (
    "bias",
    "floor",
    "act",
    "hp",
    "min_hp",
    "team_hp",
    "alive",
    "size",
    "gold",
    "deck",
    "potions",
    "round",
    "energy",
    "stars",
    "hand",
    "block",
    "danger",
    "enemy_hp",
    "targets",
    "draw",
    "known_damage",
    "known_block",
    "intent_mean",
    *PHASES,
)
ACTIONS = (
    "rule",
    "skip",
    "play",
    "potion",
    "end",
    "cost",
    "costly",
    "free",
    "stars",
    "damage",
    "overkill",
    "kill",
    "kill_threat",
    "efficiency",
    "target_hp",
    "incoming",
    "guard",
    "useful_guard",
    "waste_guard",
    "saves",
    "weak",
    "vulnerable",
    "draw",
    "strength",
    "power",
    "opening",
    "attack",
    "skill",
    "support",
    "critical_ally",
    "hp_guard",
    "hp_damage",
    "lethal_pressure",
    "end_early",
    "quality",
    "deck_growth",
    "remove",
    "shop_relic",
    "shop_card",
    "shop_leave",
    "heal",
    "smith",
    "rest_low",
    "treasure",
    "elite",
    "monster",
    "unknown",
    "path_shop",
    "path_rest",
    "path_low",
    "threat_ratio",
    "known_draw",
    "aoe",
    "frontload",
    "emergency",
    "support_guard",
    "power_vs_boss",
    "sustain",
)


@dataclass(frozen=True)
class ExpertInput:
    id: str
    label: str
    logit: float
    gate: tuple
    evidence: tuple
    features: tuple
    bias: tuple


@dataclass(frozen=True)
class Encoded:
    state: tuple
    choices: tuple[tuple[int, ...], ...]
    features: tuple[tuple, ...]
    bias: tuple[float, ...]
    experts: tuple[ExpertInput, ...]
    campaign: tuple = ()
    career: str = ""
    preferences: tuple[str, ...] = ()

    def picks(self, index):
        return list(self.choices[index])

    def style_offers(self, target):
        """Public draft indices that can start or complete one expert's build."""
        expert = next((x for x in self.experts if x.id == target), None)
        if not expert:
            return ()
        # The first two expert features indicate a source or a payoff,
        # including eligible colorless cards added by other effects.
        return tuple(
            i
            for i, (key, features) in enumerate(zip(self.preferences, expert.features))
            if "/card/" in key and (features[0] or features[1])
        )


def _state(observation):
    f = observation.frame
    detail, p = f["detail"], f["player"]
    enemies = detail.get("enemies", ())
    team = f["party"] or [p]
    health = [max(0, a["hp"]) / max(1, a["maxHp"]) for a in team]
    incoming = sum(attack(a) for a in enemies)
    block = p.get("block", 0)
    danger = max(0, incoming - block)
    cards = observation.unseen
    count = max(1, len(cards))
    intents = [sum(row) / len(row) for row in observation.intents if row]
    return (
        1.0,
        min(2, f.get("floor", 0) / 40),
        f.get("act", 1) / 3,
        p["hp"] / max(1, p["maxHp"]),
        min(health),
        sum(health) / len(health),
        sum(h > 0 for h in health) / len(health),
        len(team) / 4,
        min(2, p.get("gold", 0) / 200),
        len(p["deck"]) / 25,
        len(p["potions"]) / 3,
        min(2, detail.get("round", 0) / 6),
        detail.get("energy", 0) / 3,
        detail.get("stars", 0) / 5,
        len(detail.get("hand", ())) / 5,
        min(2, block / 20),
        min(2, danger / 16),
        min(2, sum(e["hp"] for e in enemies) / (100 * len(team))),
        len(enemies) / 3,
        observation.remaining / 15,
        sum(_damage(c.get("stats", {})) for c in cards) / (count * 10),
        sum(_guard(c.get("stats", {})) for c in cards) / (count * 8),
        min(2, sum(intents) / 16),
        *(int(f["kind"] == k) for k in PHASES),
    )


def _action(f, a, preferred, danger, hp, ally_hp, draw_damage):
    detail = f["detail"]
    foes = detail.get("enemies", ())
    op = a.get("op", "skip")
    name, category = a.get("name"), a.get("category")
    cost = max(0, a.get("cost", 0))
    target = a.get("target")
    enemy = foes[target] if target is not None and target < len(foes) else None
    remaining = enemy["hp"] + enemy["block"] if enemy else 0
    threat = attack(enemy) if enemy else 0
    stats = a.get("stats", {})
    damage, guard = _damage(stats), _guard(stats)
    focus = min(damage, remaining) if enemy else damage
    kill = 0 < remaining <= damage
    ally = a.get("ally")
    support = bool(ally and ally != f["seat"])
    if support:
        mate = f["party"][ally - 1]
        need = max(0, danger + f["player"].get("block", 0) - mate["block"])
        critical = need >= mate["hp"] or mate["hp"] < 0.35 * mate["maxHp"]
    else:
        need, critical = danger, False
    useful = min(need, guard)
    cards = drawn(a)
    power = category == "Power"
    boss = any(e["hp"] > 100 for e in foes)
    low = 1 - hp
    quality = _quality(a) if stats else 0
    return (
        preferred,
        op == "skip",
        op == "play",
        op == "potion",
        op == "end",
        cost / 3,
        cost >= 2,
        op == "play" and not cost,
        a.get("stars", 0) / 3,
        focus / 12,
        (damage - focus) / 10,
        kill,
        kill * threat / 10,
        focus / max(1, cost) / 9,
        min(2, remaining / 50),
        threat / 12,
        guard / 10,
        useful / 8,
        (guard - useful) / 8,
        need >= f["player"]["hp"] > need - useful,
        stats.get("WeakPower", 0) / 2,
        stats.get("VulnerablePower", 0) / 2,
        cards / 3,
        stats.get("StrengthPower", 0) / 3,
        power,
        power and detail.get("round", 0) == 1,
        category == "Attack",
        category == "Skill",
        support,
        critical,
        low * useful / 8,
        low * focus / 12,
        danger >= f["player"]["hp"] and kill,
        op == "end" and detail.get("energy", 0) > 0,
        quality / 12,
        f["kind"] == "reward" and op != "skip" and len(f["player"]["deck"]) > 15,
        op == "remove",
        op == "buyRelic",
        op == "buyCard",
        op == "leave",
        name in ("HEAL", "MEND"),
        name == "SMITH",
        low * (name == "HEAL"),
        name == "Treasure",
        name == "Elite",
        name == "Monster",
        name == "Unknown",
        name == "Shop",
        name == "RestSite",
        (1 - ally_hp) * (name == "RestSite"),
        threat / max(1, remaining),
        cards * draw_damage,
        damage > 0 and enemy is None and len(foes) > 1,
        focus / (12 + danger),
        op == "potion" and danger >= f["player"]["hp"],
        support * useful / 8,
        power and boss,
        stats.get("DexterityPower", 0) / 2,
    )


PREFERENCE = re.compile(r"pick/([A-Za-z]+)/(card|smith|relic|event)/[A-Z0-9_]{1,80}(?:/[A-Z0-9_]{1,80})?")


def preference(profile, action):
    """One sparse coefficient per publicly offered item. Never key it by position."""
    f = profile.frame
    key = action.get("key", "")
    phase, op = f["kind"], action.get("op")
    if op in ("take", "buyCard"):
        family = "card"
    elif op == "buyRelic":
        family = "relic"
    elif phase == "select" and f["detail"].get("cause") == "SMITH":
        family = "smith"
    elif phase == "event":
        family = "event"
        key = f["detail"].get("key", "") + "/" + key.rsplit(".", 1)[-1]
    else:
        return ""
    code = f"pick/{profile.hero}/{family}/{key}"
    return code if PREFERENCE.fullmatch(code) else ""


def encode(observation, styles=STYLES):
    """Only real engine indices enter the distribution. No invalid-action padding."""
    frame = observation.frame
    profile = Profile(frame, styles)
    state = _state(observation)
    preferred = tuple(initial_choice(frame))
    select = frame["kind"] == "select" and frame["detail"].get("cause") not in (
        "SMITH",
        "Remove",
        "SCISSORS",
        "SURVIVOR",
        "DAGGER_THROW",
        "ACROBATICS",
        "GAMBLERS_BREW",
    )
    if frame["max"] != 1 or frame["kind"] == "sphere" or select:
        # Unordered subsets and spatial puzzles use the deterministic specialist.
        options = [preferred]
    else:
        options = [(i,) for i in range(len(frame["choices"]))]
        if not frame["min"]:
            options.append(())
    danger = max(
        0, sum(attack(e) for e in frame["detail"].get("enemies", ())) - frame["player"].get("block", 0)
    )
    vectors, biases, actions = [], [], []
    for pick in options:
        a = frame["choices"][pick[0]] if pick else {}
        rule = pick == preferred
        actions.append((a, rule))
        row = _action(frame, a, rule, danger, state[3], state[4], state[20])
        vectors.append(tuple(max(-3.0, min(3.0, float(x))) for x in row))
        # A fixed, transparent rules prior keeps exploration useful early on.
        # PPO learns a residual logit for every individual legal action.
        bias = 1.3 * rule
        if frame["kind"] == "battle":
            score = _battle(frame, a)
            bias += max(-1.2, min(2.6, score / 32))
            if a["op"] in ("potion", "end") and not rule:
                bias -= 2 if score <= 0 else 0.6
        elif frame["kind"] in ("event", "camp", "store", "route"):
            bias += 0.9 * rule
        biases.append(profile.offset(a, rule, bias))
    experts = []
    for e in profile.experts:
        logit, gate = profile.gate(e)
        bonus, rows = zip(*(profile.specialist(e, a, rule) for a, rule in actions))
        experts.append(
            ExpertInput(
                e.style.id, e.style.label, logit, gate, (e.sources, e.payoffs, e.relics), rows, bonus
            )
        )
    strategic = frame["kind"] in ("camp", "reward", "store", "route", "event", "treasure") or (
        frame["kind"] == "select" and frame["detail"].get("cause") in ("SMITH", "Remove", "SCISSORS")
    )
    campaign = tuple(profile.campaign(a, rule) for a, rule in actions) if strategic else ()
    preferences = tuple(preference(profile, a) for a, _ in actions) if strategic else ()
    return Encoded(
        state,
        tuple(options),
        tuple(vectors),
        tuple(biases),
        tuple(experts),
        campaign,
        "run/" + profile.hero if strategic else "",
        preferences,
    )


def softmax(logits):
    peak = max(logits)
    exps = [math.exp(v - peak) for v in logits]
    total = sum(exps)
    return tuple(x / total for x in exps)
