"""Human-readable deck evidence for a learned, soft mixture of experts.

Identifiers refer to visible, localized game options. The rules are priors for
the policy. They don't enumerate the card pool or implement card behavior.
"""

import math
from collections import Counter
from dataclasses import dataclass

from ..policy import _damage, _guard
from .observation import attack
from .prior import LONG_GAME, event_bonus, investment, play_value
from .registry import HEROES, STYLES, Style

STARTERS = dict(
    zip(
        HEROES,
        (
            "BASH",
            "NEUTRALIZE SURVIVOR",
            "ZAP DUALCAST",
            "VENERATE FALLING_STAR",
            "BODYGUARD UNLEASH",
            "FOOLISH_SHOT",
        ),
    )
)
PREMIUM = dict(
    zip(
        HEROES,
        (
            frozenset(s.split())
            for s in (
                "OFFERING BATTLE_TRANCE SHRUG_IT_OFF INFLAME SHOCKWAVE POMMEL_STRIKE UPPERCUT",
                "ADRENALINE FOOTWORK BACKFLIP PIERCING_WAIL ACROBATICS DASH",
                "GLACIER DEFRAGMENT ECHO_FORM BALL_LIGHTNING COOLHEADED CHARGE_BATTERY",
                "BIG_BANG BULWARK GATHER_LIGHT SHINING_STRIKE GLOW PROPHESIZE",
                "DEATHBRINGER GRAVE_WARDEN PULL_AGGRO SCOURGE DEFY",
                "NOCK CHO_READY HOBBLING_SHOT BLOSSOM_SHOT WAH_CHO_KI",
            )
        ),
    )
)
DRAW = frozenset(
    """POMMEL_STRIKE BURNING_PACT BATTLE_TRANCE OFFERING SHRUG_IT_OFF
    ACROBATICS DAGGER_THROW BACKFLIP PREPARED ADRENALINE EXPERTISE REFLEX
    COOLHEADED COMPILE_DRIVER SWEEPING_BEAM OVERCLOCK FTL SCRAPE
    BIG_BANG GLOW PROPHESIZE SCOURGE SOUL DEEP_STRETCH WAH_CHO_KI""".split()
)
SCALING = frozenset(
    """INFLAME DEMON_FORM FEEL_NO_PAIN DARK_EMBRACE BARRICADE
    ACCURACY FOOTWORK NOXIOUS_FUMES AFTER_IMAGE INFINITE_BLADES
    ECHO_FORM DEFRAGMENT LOOP BUFFER MACHINE_LEARNING
    FURNACE GENESIS CHILD_OF_THE_STARS SWORD_SAGE ARSENAL
    COUNTDOWN HAUNT SHROUD DEVOUR_LIFE REAPER_FORM NECRO_MASTERY
    ARCHERY TUNE SONG_PATH SERRATED_ARROWS""".split()
)


def drawn(a):
    return min(5, max(0, a.get("stats", {}).get("Cards", 0))) if a.get("key") in DRAW else 0


@dataclass(frozen=True)
class Evidence:
    style: Style
    sources: int
    payoffs: int
    relics: int

    @property
    def strength(self):
        return min(
            4.5,
            self.sources
            + 0.65 * self.payoffs
            + 1.25 * self.relics
            + 0.75 * bool(self.sources and self.payoffs),
        )


class Profile:
    """Computed from what the player owns now. Removing cards can change direction."""

    def __init__(self, frame, styles=STYLES):
        self.frame = frame
        p = frame["player"]
        self.hero = p.get("hero") or next(
            (x["hero"] for x in frame["party"] if x.get("seat") == frame["seat"] and "hero" in x), HEROES[0]
        )
        self.deck = deck = Counter(p.get("deckIds", ()))
        # Remove one copy of each starter, even if an upgrade changed its title.
        nonbasic = deck - Counter(STARTERS[self.hero].split())
        relics = set(p.get("relicIds", ()))
        colorless = Counter(p.get("colorlessIds", ()))
        self.experts = tuple(
            Evidence(
                s,
                sum(nonbasic[k] for k in s.sources)
                + (
                    sum(v for k, v in colorless.items() if k not in s.sources and k not in s.payoffs)
                    if s.colorless
                    else 0
                ),
                sum(nonbasic[k] for k in s.payoffs),
                len(relics & s.relics),
            )
            for s in styles[self.hero]
        )
        self.progress = min(1.0, max(x.strength for x in self.experts) / 3)
        self.size = len(p.get("deck", ())) or sum(deck.values())
        counts = p.get("deckTypes", {})
        self.attacks = counts.get("Attack", 0)
        self.powers_in_deck = counts.get("Power", 0)
        self.hp = p["hp"] / max(1, p["maxHp"])
        self.danger = max(0, sum(attack(e) for e in frame["detail"].get("enemies", ())) - p.get("block", 0))
        self.floor = frame.get("floor", 0)
        self.early = self.floor <= 8
        self.powers = {s.get("key"): s.get("amount", 0) for s in p.get("powers", ())}

    def gate(self, e):
        # The learned residual is bounded so a few early samples cannot lock a
        # run to a lane. With no positive evidence all heroes start neutral.
        open_ = e.style.generalist
        bias = (
            math.log((len(self.experts) - 1) * 1.85) - 1.55 * self.progress if open_ else 0.96 * e.strength
        )
        features = (
            1.0,
            self.progress,
            min(1.0, e.sources / 3),
            min(1.0, e.payoffs / 2),
            float(bool(e.sources and e.payoffs)),
            min(1.0, e.relics),
            self.hp,
            min(1.0, self.size / 22),
            min(1.0, self.floor / 24),
        )
        return bias, features

    def play_bonus(self, a):
        """Short-horizon resources that a generic damage/block score omits."""
        return self.resource_value(a) + play_value(self, a)

    def resource_value(self, a):
        key, s = a.get("key", ""), a.get("stats", {})
        player, page = self.frame["player"], self.frame["detail"]
        energy = page.get("energy", 0)
        opening = page.get("round", 0) <= 2
        if self.hero == "Regent":
            stars = page.get("stars", 0)
            forge = max(s.get("Forge", 0), s.get("CalculatedForge", 0))
            return (
                min(1.1, forge * 0.085)
                + (0.9 if s.get("Stars") and stars < 2 else 0)
                + 0.35 * (a.get("stars", 0) > 0 and stars >= 4)
                + 0.6 * (opening and key == "FURNACE")
            )
        if self.hero == "Ironclad":
            return (
                0.85 * bool(s.get("StrengthPower") and opening)
                + 0.4 * (key in ("BASH", "THUNDERCLAP") and energy > a.get("cost", 0))
                - 1.1 * bool(s.get("HpLoss") and self.hp < 0.3)
            )
        if self.hero == "Silent":
            return (
                0.65 * (key in ("ACCURACY", "INFINITE_BLADES", "NOXIOUS_FUMES") and opening)
                + 0.75 * (key in ("BLADE_DANCE", "CLOAK_AND_DAGGER"))
                + 0.6 * (key in ("ADRENALINE", "BACKFLIP") and energy > 0)
            )
        if self.hero == "Defect":
            return (
                0.95 * (s.get("FocusPower", 0) > 0)
                + 0.8 * (key in ("GLACIER", "COOLHEADED", "COLD_SNAP"))
                + 0.75 * (key in ("ZAP", "BALL_LIGHTNING", "DUALCAST", "CHILL"))
                - 1.6 * (key == "DUALCAST" and not player.get("orbs"))
            )
        if self.hero == "Necrobinder":
            return min(1.2, s.get("DoomPower", 0) * 0.07) + min(
                1.2, s.get("Summon", 0) * (0.19 if self.danger or not sum(player.get("pets", ())) else 0.09)
            )
        aim = self.powers.get("AIM_POWER", 0)
        return (
            0.8 * (aim < 5 and s.get("AimPower", 0) > 0)
            + 0.55 * (aim >= 5 and key.endswith("_SHOT"))
            + 0.55 * (opening and key in ("SONG_PATH", "TUNE"))
        )

    def draft(self, a):
        """Absolute card value, so a skip can beat three redundant offers."""
        key, stats = a.get("key", ""), a.get("stats", {})
        cost = max(0, a.get("cardCost", a.get("cost", 0)))
        damage, block = _damage(stats), _guard(stats)
        hits = damage + 0.65 * stats.get("DoomPower", 0)
        useful = (
            min(2.3, (hits + block + 3 * drawn(a) + 2 * stats.get("Summon", 0)) / (6 + 2.8 * cost))
            + 0.38 * bool(stats.get("WeakPower") or stats.get("VulnerablePower"))
            + 0.55 * (a.get("category") == "Power")
            + 0.85 * (key in PREMIUM[self.hero])
        )
        if self.early and hits >= 8:
            useful += 0.6
        if self.hp < 0.5 and block:
            useful += 0.4
        if cost >= 3 and not stats.get("Energy"):
            useful -= 0.35
        return useful - min(1.2, 0.38 * self.deck[key]) - 0.32 * bool(a.get("stars", 0))

    def offset(self, a, rule, default):
        kind = self.frame["kind"]
        op, key = a.get("op"), a.get("key", "")
        if kind == "battle" and op == "play":
            return default + self.play_bonus(a)
        # At high health, give the long-term benefit of an upgrade priority.
        if (
            kind == "camp"
            and a.get("name") == "HEAL"
            and self.hp > (0.68 if self.hero in LONG_GAME else 0.82)
        ):
            return -12.0
        if kind == "camp" and a.get("name") == "HATCH" and self.hp > 0.62:
            return 7.0
        if kind == "event":
            score = event_bonus(self.frame, self.hp, self.hero, a)
            return default if score is None else score
        if kind == "reward":
            if not a:
                extra = min(2.2, max(0, self.size - 12) * 0.27) if self.hero in LONG_GAME else 0.0
                return 0.75 + min(1.52, max(0, self.size - 12) * 0.145) + extra
            return self.draft(a) + investment(self, a, SCALING) if op == "take" else 0.48
        if kind == "store" and op == "buyCard":
            return self.draft(a) + investment(self, a, SCALING) - a.get("cost", 0) / 135
        if kind == "select":
            cause = self.frame["detail"].get("cause", "")
            if cause == "SMITH":
                return self.draft(a) + 0.45 * rule + investment(self, a, SCALING)
            if cause == "Remove" or "SCISSORS" in cause:
                return 1.65 * rule + 1.3 * key.startswith("STRIKE_") - 0.45 * self.draft(a)
            if cause in ("SURVIVOR", "DAGGER_THROW", "ACROBATICS", "GAMBLERS_BREW"):
                return 3.0 * (key in ("REFLEX", "TACTICIAN", "UNTOUCHABLE")) + 1.3 * rule
        return default

    def specialist(self, evidence, a, rule):
        style, key = evidence.style, a.get("key")
        stage = self.frame["kind"]
        is_source = key in style.sources or (style.colorless and a.get("colorless", False))
        payoff = key in style.payoffs
        payoff_ready = payoff and evidence.sources > 0
        complement = is_source and evidence.payoffs > 0
        drafting = stage in ("reward", "store")
        play = stage == "battle"
        upgrading = stage == "select" and self.frame["detail"].get("cause") == "SMITH"
        scale = min(1.0, evidence.strength / 3)
        bonus = (
            1.45 * is_source
            + 0.95 * complement
            + 2.45 * payoff_ready
            - 0.4 * (payoff and not payoff_ready and not is_source)
        )
        if play:
            bonus = 0.42 * is_source + 0.65 * payoff + 0.32 * complement
        elif not (drafting or upgrading):
            bonus = 0.0
        if style.generalist and drafting and self.early and a.get("category") == "Attack":
            bonus += 0.32
        stats = a.get("stats", {})
        row = (
            float(is_source),
            float(payoff),
            float(payoff_ready),
            float(complement),
            scale * (is_source or payoff),
            float(rule),
            float(not a),
            float(drafting and is_source),
            float(upgrading and (is_source or payoff)),
            float(play and payoff),
            min(2.0, _damage(stats) / 14),
            min(2.0, _guard(stats) / 10),
            drawn(a) / 3,
            float(a.get("category") == "Power"),
            float(a.get("op") == "end"),
            float(a.get("op") == "potion"),
            min(1.0, max(0, a.get("cost", 0)) / 3),
            float(a.get("name") == "HEAL"),
            float(a.get("name") == "Elite"),
        )
        return bonus, row

    def campaign(self, a, rule):
        """Per-character strategic policy. No features from a search result."""
        op, key, name = a.get("op"), a.get("key"), a.get("name")
        page, phase = self.frame["detail"], self.frame["kind"]
        stats = a.get("stats", {})
        category = a.get("category")
        attack_card, skill, power = category == "Attack", category == "Skill", category == "Power"
        smith = page.get("cause") == "SMITH"
        heal = name == "HEAL"
        rest = name == "RestSite"
        skip = not a
        empty = self.size < 14
        pressure = self.attacks / max(1, self.size)
        missing = 1 - self.hp
        advanced = min(self.floor / 25, 1.0)
        tags = [e for e in self.experts[1:] if key in e.style.sources or key in e.style.payoffs]
        fit = max((e.strength for e in tags), default=0.0) / 4.5
        return (
            float(rule),
            float(skip),
            skip * advanced,
            skip * min(1.0, self.size / 20),
            float(attack_card),
            float(skill),
            float(power),
            attack_card * pressure,
            float(attack_card and empty),
            float(skill and self.hp < 0.5),
            float(power and not self.powers_in_deck),
            min(2.0, _damage(stats) / 12),
            min(2.0, _guard(stats) / 10),
            drawn(a) / 3,
            min(1.0, max(0, a.get("cardCost", a.get("cost", 0))) / 3),
            float(key in SCALING),
            float(key in PREMIUM[self.hero]),
            min(2, self.deck[key]),
            fit,
            float(bool(tags)),
            float(smith and key in SCALING),
            float(smith and attack_card),
            float(heal),
            heal * missing,
            heal * advanced,
            float(name == "SMITH"),
            float(op == "buyCard"),
            float(op == "buyRelic"),
            float(op == "remove"),
            float(op == "leave"),
            float(name == "Monster"),
            float(name == "Elite"),
            float(name == "Unknown"),
            float(name == "Shop"),
            float(rest),
            rest * missing,
            float(phase == "event" and rule),
            float(phase == "route" and rule),
            float(phase == "reward" and rule),
        )
