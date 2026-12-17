"""Offline, deterministic policy. Scores only legal choices supplied by the engine."""


from functools import lru_cache


def pressure(frame):
    """Estimate incoming damage after the current player's block."""
    enemies = frame.get("detail", {}).get("enemies", [])
    total = sum(max(0, intent.get("damage", 0)) for enemy in enemies
                for intent in enemy.get("intents", []))
    return max(0, total - frame["player"]["block"])


def _damage(stats):
    base = max(stats.get(key, 0) for key in ("Damage", "CalculatedDamage", "OstyDamage", "CalculatedDoom"))
    return base * max(1, stats.get("HitCount", 1)) + 2 * stats.get("PoisonPower", 0)


def _guard(stats):
    return max(stats.get("Block", 0), stats.get("CalculatedBlock", 0))


def _potion(frame, action, danger):
    player = frame["player"]
    hp = player["hp"]
    key = action.get("key", "")
    emergency = danger >= hp or (hp < 20 and danger >= 7)
    boss = any(e["hp"] > 100 for e in frame["detail"]["enemies"])
    ally = action.get("ally")
    if ally and ally != frame["seat"]:
        teammate = frame["party"][ally - 1]
        # Save a teammate facing lethal damage with a defensive potion.
        if key in ("BLOCK_POTION", "SHIP_IN_A_BOTTLE"):
            return 120 if danger + player["block"] >= teammate["block"] + teammate["hp"] else -2
        return -2
    if key in ("BLOCK_POTION", "SHIP_IN_A_BOTTLE"):
        return 76 if emergency or danger >= 12 else -1
    if key in ("STRENGTH_POTION", "DEXTERITY_POTION", "POWER_POTION", "LIQUID_BRONZE"):
        return 61 if boss or frame["detail"]["round"] == 1 and danger > 10 else -1
    return 65 if emergency or boss and frame["detail"]["round"] == 1 else -1


def _battle(frame, action):
    op = action["op"]
    if op == "end":
        return 0
    danger = pressure(frame)
    hp = frame["player"]["hp"]
    if op == "potion":
        return _potion(frame, action, danger)
    stats = action.get("stats", {})
    cost = max(1, action["cost"])
    enemies = frame["detail"]["enemies"]
    damage, guard = _damage(stats), _guard(stats)
    target = action.get("target")
    focus = 0
    if target is not None:
        enemy = enemies[target]
        remaining = enemy["hp"] + enemy["block"]
        if damage >= remaining > 0:
            return 200 - cost
        incoming = sum(i.get("damage", 0) for i in enemy.get("intents", []))
        focus = 25 / max(1, remaining) + min(incoming, 15) / 5
    if guard and danger and (danger >= 4 or action["cost"] == 0 or danger >= hp):
        return 50 + min(danger, guard) / cost + min(guard, damage) / cost
    if stats.get("WeakPower") and danger > 8:
        return 49 + damage / cost
    if action.get("category") == "Power":
        return 25
    if damage:
        spread = len(enemies) if target is None else 1
        return 12 + damage * spread / cost + focus + stats.get("VulnerablePower", 0) * 3
    if guard:
        return -1
    if action.get("category") == "Attack":
        return 14 + focus
    if stats.get("StrengthPower", 0) > 0:
        return 26
    return 21 if action["cost"] == 0 else 3


def _quality(action):
    stats = action.get("stats", {})
    return (_damage(stats) + _guard(stats) + stats.get("Cards", 0) * 3
            + stats.get("StrengthPower", 0) * 6 + stats.get("VulnerablePower", 0) * 2
            + stats.get("WeakPower", 0) * 3 + (6 if action.get("category") == "Power" else 0)
            ) / max(1, action.get("cost", 0))


def _select(frame):
    options = frame["choices"]
    cause = frame.get("detail", {}).get("cause", "")
    if cause == "SMITH":
        order = sorted(range(len(options)), key=lambda i: -_quality(options[i]))
    elif cause == "Remove" or "SCISSORS" in cause:
        def keep(item):
            if item.get("category") in ("Curse", "Status"):
                return -2
            if item.get("key", "").startswith("STRIKE_"):
                return -1
            return _quality(item)
        order = sorted(range(len(options)), key=lambda i: keep(options[i]))
    elif cause in ("SURVIVOR", "DAGGER_THROW", "ACROBATICS", "GAMBLERS_BREW"):
        order = sorted(range(len(options)), key=lambda i: _quality(options[i]))
    else:
        order = range(len(options))
    return list(order[:frame["min"]])


def _finisher(frame):
    """Check whether several attacks together can remove a threat this turn."""
    options = frame["choices"]
    state = frame["detail"]
    energy, stars = state.get("energy", 3), state.get("stars", 0)
    finishes = []
    for target, enemy in enumerate(state["enemies"]):
        # Each physical card has at most one legal action per enemy. Build a
        # 0/1 budget table, tracking energy and stars as independent resources.
        plans = {(0, 0): (0, ())}
        for i, action in enumerate(options):
            if action["op"] != "play" or action.get("target") != target:
                continue
            damage = _damage(action.get("stats", {}))
            if not damage:
                continue
            for (used, spent), (dealt, turn) in list(plans.items()):
                cost = used + max(0, action["cost"]), spent + action.get("stars", 0)
                if cost[0] > energy or cost[1] > stars:
                    continue
                if plans.get(cost, (-1, ()))[0] < dealt + damage:
                    plans[cost] = dealt + damage, turn + (i,)
        for (used, spent), (dealt, turn) in plans.items():
            if turn and dealt >= enemy["hp"] + enemy["block"]:
                incoming = sum(i.get("damage", 0) for i in enemy.get("intents", []))
                finishes.append((incoming - used - .5 * spent, -len(turn), turn))
    if finishes:
        turn = max(finishes)[2]
        return max(turn, key=lambda i: (options[i].get("stats", {}).get("VulnerablePower", 0),
                                       -options[i]["cost"]))
    return None


def _route(frame):
    """Look ahead up to five rows, using the least healthy living member."""
    player = frame["player"]
    party = frame.get("party") or [player]
    health = min((p["hp"] / p["maxHp"] for p in party if p["hp"] > 0), default=1)
    weights = {"RestSite": 9 if health < .77 else 4, "Shop": 6 if player["gold"] >= 110 else 0,
               "Treasure": 10, "Elite": -7 if health < .8 else -2, "Unknown": 3, "Monster": 2}
    nodes = {(p["x"], p["y"]): p for p in frame.get("detail", {}).get("map", [])}

    @lru_cache(None)
    def future(x, y, depth):
        point = nodes.get((x, y))
        if not point or depth <= 0:
            return 0
        kind = point["room"]
        weight = 2 if depth < 5 and kind == "Shop" else weights.get(kind, 1)
        return weight + .75 * max((future(nx, ny, depth - 1) for nx, ny in point["exits"]), default=0)

    def score(i):
        option = frame["choices"][i]
        if nodes and "text" in option:
            x, y = map(int, option["text"].split(","))
            return future(x, y, 5)
        return weights.get(option["name"], 1)
    return max(range(len(frame["choices"])), key=score)


def _divination(frame):
    # Evaluate only visible clues. Covered cells contain no item information.
    board = frame["detail"]["cells"]
    width = frame["detail"]["width"]

    def score(i):
        area = frame["choices"][i]["area"]
        neighbours = set()
        for cell in area:
            y, x = divmod(cell, width)
            for row, col in ((y+1, x), (y-1, x), (y, x-1), (y, x+1)):
                if 0 <= col < width and 0 <= row*width+col < len(board):
                    neighbours.add(row * width + col)
        weights = {"R": 8, "P": 3, "C": 4, "G": 4, "X": -12}
        return len(area) + sum(weights.get(board[j], 0) for j in neighbours)

    return max(range(len(frame["choices"])), key=score)


def choose(frame):
    """Return zero-based indices for the current prompt, including multiple selections."""
    options, kind, player = frame["choices"], frame["kind"], frame["player"]
    hp = player["hp"] / max(1, player["maxHp"])
    if kind == "select":
        return _select(frame)
    if not options:
        return []

    def best(score):
        return max(range(len(options)), key=lambda i: score(options[i]))

    if kind == "sphere":
        return [_divination(frame)]
    if kind == "battle":
        first = _finisher(frame)
        return [first if first is not None else best(lambda item: _battle(frame, item))]
    if kind == "reward":
        pick = best(_quality)
        if _quality(options[pick]) < 7 and len(player["deck"]) >= 14 and frame["min"] == 0:
            return []
        return [pick]
    if kind == "event" and len(options) > 1:
        event = frame.get("detail", {}).get("key")
        if event == "SLIPPERY_BRIDGE":
            return [best(lambda o: o.get("key", "").endswith(".OVERCOME"))]
        if event != "NEOW" or hp < .5:
            return [len(options) - 1]
    if kind == "route":
        return [_route(frame)]
    if kind == "camp":
        if hp >= .72:
            aid = [(frame["party"][o["ally"] - 1], i) for i, o in enumerate(options)
                   if o["name"] == "MEND" and o.get("ally")]
            critical = [(p["hp"] / p["maxHp"], i) for p, i in aid if p["hp"] < .4 * p["maxHp"]]
            if critical:
                return [min(critical)[1]]
        return [best(lambda o: o["name"] == ("HEAL" if hp < .72 else "SMITH"))]
    if kind == "store":
        return [best(lambda o: {"buyRelic": 3, "remove": 2, "leave": 1}.get(o["op"], 0))]
    if kind == "treasure":
        return [(frame["seat"] - 1) % len(options)]
    return [0]
