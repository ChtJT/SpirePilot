"""Exercise the real installed game across seeds. Does not persist any game assets."""

import argparse
import concurrent.futures
import itertools
import json
import random
from collections import Counter, deque

from spirepilot.client import connect
from spirepilot.install import discover
from spirepilot.policy import choose


SEEDS = ("test RUN2026 alpha beta gamma delta trial smoke 42 summit LANTEST demo family SPIRAL RUNE "
         "COOP snow summit2 beta2 family2 time magic pod zig torch water honey awake fear dance daily "
         "winter fire cake apple watch snake party lucky001 tower").split()
PARTIES = ["Ironclad", "Silent", "Necrobinder", "Defect", "Regent",
           "Ironclad,Silent", "Necrobinder,Regent", "Defect,Ironclad,Silent",
           "Regent,Ironclad,Silent,Necrobinder"]
MIXED = ["Necrobinder", "Regent", "Silent", "Ironclad,Defect", "Silent,Necrobinder",
         "Defect,Ironclad,Regent", "Silent,Regent,Defect,Necrobinder", "Ironclad,Ironclad"]


def varied(frame, rng):
    pick = choose(frame)
    if frame["kind"] == "battle":
        if rng.random() < .11:
            actions = [i for i, c in enumerate(frame["choices"]) if c["op"] != "end"]
            if actions:
                return [rng.choice(actions)]
    elif frame.get("detail", {}).get("key") != "SLIPPERY_BRIDGE" and rng.random() < .7:
        return rng.sample(range(len(frame["choices"])), rng.randint(frame["min"], frame["max"]))
    return pick


def exercise(install, host, seed, party, vary):
    rng = random.Random(seed + party)
    recent = deque(maxlen=4)
    row = {"seed": seed, "party": party}
    try:
        with connect(install, host, seed, party, 0, "zh") as run:
            for step in range(3001):
                f = run.read()
                if f["kind"] == "done":
                    return dict(row, result="win" if f["detail"]["won"] else "loss",
                                steps=step, floor=f["floor"])
                picks = varied(f, rng) if vary else choose(f)
                recent.append([f["id"], f["kind"], f["seat"], picks])
                run.answer(f, picks)
            raise RuntimeError("Step limit exceeded")
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        return dict(row, result="error", error=str(exc)[:500], recent=list(recent))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game")
    parser.add_argument("--varied", action="store_true", help="Vary legal decisions with a seeded RNG")
    parser.add_argument("--jobs", type=int, default=2, choices=range(1, 9))
    parser.add_argument("--seed", action="append")
    args = parser.parse_args()
    install = discover(args.game)
    host = install.build()
    seeds = args.seed or ([f"mixed{i}" for i in range(36)] if args.varied else SEEDS)
    work = itertools.product(seeds, MIXED if args.varied else PARTIES)
    counts = Counter()
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        def play(pair):
            return exercise(install, host, *pair, args.varied)
        for row in pool.map(play, work):
            counts[row["result"]] += 1
            print(json.dumps(row, ensure_ascii=False), flush=True)
    print(json.dumps({"counts": counts}))
    return int(bool(counts["error"]))


if __name__ == "__main__":
    raise SystemExit(main())
