"""Longer-term priors for options whose benefits outlast the search horizon.

These are adjustable policy biases for visible option identifiers. They never
look up the next room, the hidden draw order or an event's random outcome.
"""

from ..policy import _quality, choose

# The broader draft and scaling prior is only enabled for the roles where
# development runs supported it. The other roles retain their expert priors.
LONG_GAME = frozenset(("Regent", "Ironclad", "Defect", "Necrobinder"))


def ids(s):
    return frozenset(s.split())


ENGINE = ids("""INFERNO DEMON_FORM HELLRAISER STAMPEDE INFLAME CRIMSON_MANTLE
    FOOTWORK ABRASIVE NOXIOUS_FUMES SERPENT_FORM AFTERIMAGE SPEEDSTER TRACKING
    DEFRAGMENT ECHO_FORM BULK_UP BUFFER
    FURNACE ETERNAL_ARMOR BLACK_HOLE NEUTRON_AEGIS
    CALCIFY COUNTDOWN NECRO_MASTERY LETHALITY REAPER_FORM NEUROSURGE
    ARCHERY SERRATED_ARROWS""")
IMPACT = ids("""UPPERCUT FLAME_BARRIER BATTLE_TRANCE OFFERING IMPERVIOUS SHRUG_IT_OFF
   DISARM WHIRLWIND SHOCKWAVE PERFECTED_STRIKE
   DASH PIERCING_WAIL BACKFLIP ADRENALINE BLADE_DANCE DIE_DIE_DIE LEG_SWEEP
   BALL_LIGHTNING COLD_SNAP GLACIER GO_FOR_THE_EYES CHARGE_BATTERY ELECTRODYNAMICS
   BIG_BANG BULWARK GLITTERSTREAM GATHER_LIGHT THE_SMITH GLOW SHINING_STRIKE
   DEATHBRINGER BLIGHT_STRIKE SCOURGE HIGH_FIVE DEFY GRAVE_WARDEN PULL_AGGRO
   HOBBLING_SHOT CHO_READY CHO_FIRM ARROW_STAB NOCK WAH_CHO_KI DEEP_STRETCH""")
AVOID = ids("GUNK_UP SORROWFUL_STRIKE CLASH WILD_STRIKE")

EVENTS = {
    "NEOW": "STONE_HUMIDIFIER FISHING_ROD NUTRITIOUS_OYSTER LAVA_ROCK SILVER_CRUCIBLE GOLDEN_PEARL LARGE_CAPSULE NEOWS_TORMENT ARCANE_SCROLL NEOWS_TALISMAN LOST_COFFER",
    "OROBAS": "PRISMATIC_GEM SAND_CASTLE ARCHAIC_TOOTH TOUCH_OF_OROBAS GLASS_EYE RADIANT_PEARL",
    "PAEL": "PAELS_FLESH PAELS_BLOOD PAELS_LEGION PAELS_TOOTH PAELS_HORN",
    "DARV": "SOZU ECTOPLASM VELVET_CHOKER PHILOSOPHERS_STONE ASTROLABE PANDORAS_BOX CALLING_BELL",
    "TEZCATARA": "NUTRITIOUS_SOUP YUMMY_COOKIE VERY_HOT_COCOA TOASTY_MITTENS TOY_BOX PUMPKIN_CANDLE",
    "SUNKEN_STATUE": "GRAB_SWORD",
    "BRAIN_LEECH": "SHARE_KNOWLEDGE",
    "BYRDONIS_NEST": "EAT",
    "SUNKEN_TREASURY": "FIRST_CHEST",
    "INFESTED_AUTOMATON": "STUDY",
    "WELLSPRING": "BOTTLE",
    "TEA_MASTER": "EMBER_TEA BONE_TEA",
    "THE_LEGENDS_WERE_TRUE": "NAB_THE_MAP",
    "WATERFALL_OF_OBVIOUS_SECRETS": "NEGOTIATE BE_NICE",
    "SAPPHIRE_SEED": "EAT",
    "DOORS_OF_LIGHT_AND_DARK": "LIGHT",
    "MUSEUM_OF_TORTURE": "TAKE",
    "DOLL_ROOM": "RANDOM",
    "WHISPERING_HOLLOW": "GOLD",
    "WUPPY_IN_TROUBLE": "HELP_IMMEDIATELY BE_CAUTIOUS",
    "DROWNING_BEACON": "BOTTLE",
    "SYMBIOTE": "APPROACH",
    "CRYSTAL_SPHERE": "UNCOVER_FUTURE",
}


def event_bonus(f, hp, hero, a):
    # Leave unrecognized events to the base policy.
    if hero == "Silent":
        return None
    event = f["detail"].get("key")
    code = a.get("key", "").split(".")[-1]
    picks = EVENTS.get(event)
    if event == "ROOM_FULL_OF_CHEESE" and hp < 0.8:
        picks = "GORGE"
    if event == "THIS_OR_THAT" and hp > 0.45:
        picks = "PLAIN"
    if event == "COLOSSAL_FLOWER" and hp < 0.82:
        picks = "EXTRACT_CURRENT_PRIZE_1 EXTRACT_CURRENT_PRIZE_2 EXTRACT_INSTEAD"
    if event == "SPIRIT_GRAFTER" and hp < 0.82:
        picks = "LET_IT_IN"
    if picks and code in picks.split():
        return 6.25 - 0.37 * picks.split().index(code)
    return None


def investment(profile, a, scaling):
    if profile.hero not in LONG_GAME:
        return 0.0
    result = 0.0
    phase = profile.frame["kind"]
    upgrade = phase == "select" and profile.frame["detail"].get("cause") == "SMITH"
    if phase in ("reward", "store") and a.get("op") in ("buyCard", "take") or upgrade:
        k = a.get("key")
        stats = a.get("stats", {})
        scale = 1 if not upgrade else 0.72
        attack = a.get("category") == "Attack"
        defense = (
            stats.get("Block")
            or stats.get("Summon")
            or stats.get("WeakPower")
            or stats.get("DexterityPower")
        )
        crowded = profile.attacks > max(5, profile.size * 0.5)
        first = profile.powers_in_deck < 2
        value = 0.0
        if k in ENGINE:
            value = 5.9 if first else 4.3
        elif k in IMPACT:
            value = 2.2
        elif k in scaling:
            value = 1.65
        if k in AVOID:
            value -= 2.7
        if k == "PERFECTED_STRIKE" and profile.deck[k]:
            value += 1.3
        if k in ("BLADE_DANCE", "CLOAK_AND_DAGGER", "LEADING_STRIKE") and profile.deck["ACCURACY"]:
            value += 2.0
        if (k == "HAUNT" and profile.deck["GRAVE_WARDEN"] + profile.deck["REAVE"] > 0) or (
            k == "SHROUD" and profile.deck["SCOURGE"] + profile.deck["DEATHBRINGER"]
        ):
            value += 3.0
        if attack and crowded and not defense:
            value -= 1.45
        if defense and crowded:
            value += 1.0
        if (a.get("cardCost", a.get("cost")) or 0) == 0:
            value += 0.5
        if not upgrade:
            value -= min(1.4, profile.deck[k] * 0.55)
        result += value * scale
    return result


def play_value(profile, a):
    if profile.hero not in LONG_GAME:
        return 0.0
    result = 0.0
    page = profile.frame["detail"]
    tough = sum(e["hp"] for e in page.get("enemies", ())) > 70
    key = a.get("key")
    if a.get("category") == "Power":
        if tough:
            result += (2.75 if key in ENGINE else 1.15) if page.get("round", 1) <= 4 else 0.7
        elif key in ENGINE:
            result += 0.96
    if key in ("ZAP", "BALL_LIGHTNING", "COLD_SNAP", "GLACIER", "DUALCAST", "COOLHEADED", "CHILL"):
        orbs = profile.frame["player"].get("orbs", [])
        if key == "DUALCAST":
            if orbs:
                result += 2.5 if orbs[0] == "LIGHTNING_ORB" else 1.35 if profile.danger else 0
        elif key in ("CHILL", "GLACIER"):
            result += 2.4
        elif key == "ZAP":
            result += 1.32
        else:
            result += 0.83
    if key in ("BLADE_DANCE", "CLOAK_AND_DAGGER", "LEADING_STRIKE", "BUNDLE_OF_JOY"):
        result += 1.25
    if key in ("ADRENALINE", "BIG_BANG", "BATTLE_TRANCE", "THE_SMITH", "OFFERING"):
        result += 1.5
    if key in ("FLAME_BARRIER", "CHO_FIRM", "GLITTERSTREAM") and profile.danger > 4:
        result += 1.0
    if key in ("PIERCING_WAIL", "DISARM") and profile.danger > 4:
        result += 1.85
    if key == "BLIGHT_STRIKE":
        result += 1.55
    return result


def initial_choice(f):
    if f["kind"] == "select" and f["choices"] and f["max"] > 0:
        cause = f["detail"].get("cause") or ""

        def quality(i):
            c = f["choices"][i]
            return (
                _quality(c)
                + 8 * (c.get("category") == "Power")
                - 3 * (c.get("category") in ("Curse", "Status"))
            )

        order = sorted(range(len(f["choices"])), key=quality, reverse=True)
        if cause in (
            "ATTACK_POTION",
            "SKILL_POTION",
            "POWER_POTION",
            "COLORLESS_POTION",
            "NEOWS_FURY",
            "HOLOGRAM",
            "HEADBUTT",
            "SNAP",
            "ARMAMENTS",
            "QUASAR",
        ) or cause.endswith(
            (
                "LEAD_PAPERWEIGHT",
                "POMANDER",
                "MAINTAIN_CONTROL",
                "LIGHT",
                ".PUSH",
                "READ_THE_BACK",
                "READ_PASSAGE",
            )
        ):
            return order[: f["max"]]
        if cause in ("SCULPTING_STRIKE",) or cause.endswith(("NEW_LEAF", "DARK", "KILL_WITH_FIRE")):
            return sorted(
                order,
                key=lambda i: (
                    f["choices"][i].get("category") not in ("Curse", "Status"),
                    not f["choices"][i].get("key", "").startswith("STRIKE_"),
                    quality(i),
                ),
            )[: f["min"]]
    return choose(f)
