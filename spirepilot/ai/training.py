"""Forward-only team trajectories and synchronous on-policy training."""

import csv
import hashlib
import json
import math
import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, replace
from statistics import mean

from ..client import connect, validate
from ..install import release, steam_build
from . import DEFAULT_SIMS
from .model import Model
from .observation import Memory
from .ppo import Step, Trainer, returns
from .registry import HEROES
from .search import Worker
from .styles import Profile
from .team import Squad

# Repeated role and party-size rotation, including the public beta's sixth hero.
ROSTERS = (
    "Ironclad",
    "Silent,Defect",
    "Regent,Ironclad,Silent,Necrobinder",
    "Necrobinder,Regent,Defect",
    "Defect",
    "Ironclad,Silent,Defect,Regent",
    "Regent",
    "Necrobinder,Ironclad",
    "Silent",
    "Defect,Silent,Ironclad",
    "Necrobinder",
    "Silent,Defect,Necrobinder,Regent",
    "Fool",
    "Fool,Regent",
    "Necrobinder,Silent,Fool",
    "Ironclad,Silent,Defect,Fool",
)


@dataclass
class Episode:
    steps: list[Step]
    bootstrap: float
    result: str
    floor: int
    interactions: int = 0
    simulations: int = 0


def reward(before, after):
    """Shared team return. All state differences refer to displayed quantities."""

    def health(f):
        party = f["party"] or [f["player"]]
        return mean(max(0, p["hp"]) / max(1, p["maxHp"]) for p in party)

    result = -0.001
    result += 0.35 * max(0, after["floor"] - before["floor"])
    result += 1.5 * max(0, after["act"] - before["act"])
    hp_change = health(after) - health(before)
    result += hp_change * (2 if hp_change > 0 else 5)
    if before["kind"] == after["kind"] == "battle" and before["floor"] == after["floor"]:
        old, new = before["detail"]["enemies"], after["detail"]["enemies"]
        damage = sum(e["hp"] for e in old) - sum(e["hp"] for e in new)
        result += 0.006 * max(-20, min(40, damage)) / max(1, len(before["party"]))
        result += 0.08 * max(0, len(old) - len(new))
    if after["kind"] == "done":
        result += 8 if after["detail"]["won"] else -2
    return result


def rollout(engine, model, rng, limit):
    """One read, one chosen reply, one read. No rewind, peek, clone or branching."""
    memory = defaultdict(Memory)
    frame = engine.read()
    observation = memory[frame["seat"]].observe(frame)
    steps = []
    while frame["kind"] != "done" and len(steps) < limit:
        inp = model.encode(observation)
        prob = model.policy(inp)
        index = rng.choices(range(len(prob)), weights=prob, k=1)[0]
        engine.answer(frame, validate(frame, inp.picks(index)))
        frame = engine.read()
        after = memory[frame["seat"]].observe(frame)
        steps.append(
            Step(
                inp,
                index,
                math.log(max(prob[index], 1e-30)),
                model.value(inp),
                reward(observation.frame, after.frame),
            )
        )
        observation = after
    if frame["kind"] == "done":
        return Episode(steps, 0.0, "win" if frame["detail"]["won"] else "loss", frame["floor"])
    return Episode(steps, model.value(model.encode(observation)), "limit", frame["floor"])


def _progress(before, after):
    """Value progress between decisions, without rewarding repeated healing."""
    p, q = before["player"], after["player"]
    hp = q["hp"] / max(1, q["maxHp"]) - p["hp"] / max(1, p["maxHp"])
    value = 0.18 * (after["floor"] - before["floor"]) + 0.42 * (after["act"] - before["act"]) + 0.35 * hp
    if after["kind"] == "done":
        value += 4.0 if after["detail"]["won"] else -0.8
    return value


class Practice:
    """Training-only exploration and a once-per-run reward for new owned evidence."""

    def __init__(self, target, styles):
        self.target = target
        self.styles = styles
        self.reached = set()

    def explore(self, inp):
        offers = inp.style_offers(self.target)
        if not offers:
            return None
        # Store the adjusted logits in the training observation so PPO's
        # likelihood and its gradient agree with the actual sampler.
        bias = tuple(b + (1.75 if j in offers else 0.0) for j, b in enumerate(inp.bias))
        return replace(inp, bias=bias)

    def observe(self, frame):
        expert = next(e for e in Profile(frame, self.styles).experts if e.style.id == self.target)
        bonus = 0.0
        for name, matched, value in (
            ("source", expert.sources, 2.5),
            ("payoff", expert.payoffs, 1.25),
            ("pair", expert.sources and expert.payoffs, 4.0),
        ):
            if matched and name not in self.reached:
                self.reached.add(name)
                bonus += value
        return bonus


def climb(engine, bots, rng, limit, preferences=False, practice=None):
    """Semi-Markov rollout. PPO sees only its own sampled strategic choices.

    Search-based combat and forced prompts are part of the transition between
    two strategic observations. Their actions have no on-policy likelihood.
    """
    model = bots.model
    coach = Practice(practice, model.styles) if practice else None
    steps, pending, sims = [], None, 0
    bonus = 0.0
    for n in range(limit + 1):
        frame = engine.read()
        obs = bots.observe(frame)
        if coach and (n == 0 or pending and pending[-1] + 1 == n):
            gained = coach.observe(obs.frame)
            if pending and pending[1] in pending[0].style_offers(practice):
                bonus = gained
        done = frame["kind"] == "done"
        inp = None
        if not done and n < limit and frame["kind"] not in ("battle", "sphere"):
            inp = model.encode(obs)
        strategic = inp and inp.campaign and len(inp.choices) > 1
        if preferences and strategic:
            strategic = any(inp.preferences)
        if coach and strategic:
            inp = coach.explore(inp)
            strategic = inp is not None
        if pending and (strategic or done or n == limit):
            old, action, logp, value, before, _ = pending
            steps.append(Step(old, action, logp, value, _progress(before, obs.frame) + bonus))
            bonus = 0.0
        if done or n == limit:
            terminal = ("win" if frame["detail"]["won"] else "loss") if done else "limit"
            bootstrap = 0.0 if done else model.value(model.encode(obs), True)
            return Episode(steps, bootstrap, terminal, frame["floor"], n, sims)
        if strategic:
            if coach:
                # An unrelated event can also give the player a card.
                # Count existing evidence without rewarding this decision for it.
                coach.observe(obs.frame)
            probs = model.policy(inp)
            action = rng.choices(range(len(probs)), weights=probs, k=1)[0]
            pending = inp, action, math.log(max(1e-30, probs[action])), model.value(inp, True), obs.frame, n
            picks = inp.picks(action)
        else:
            decision = bots.decide(obs, "hybrid")
            sims += decision.simulations
            picks = decision.picks
        engine.answer(frame, validate(frame, picks))


def configuration(args):
    """Recover the exact task and schedule of a checkpoint, including the hero."""
    defaults = dict(
        prefix="TRAIN",
        campaign=False,
        preferences=False,
        mixed=False,
        ascension=0,
        lang="zh",
        limit=4000,
        epochs=3,
        group=12,
        batch=192,
        lr=0.004,
        simulations=DEFAULT_SIMS,
    )
    if args.resume:
        _, meta, optimizer = Model.read(args.resume)
        if not optimizer or args.add:
            raise ValueError("续训需要含优化器的训练文件。用推理模型起步或添加流派请用 --init")
        roster = meta.get("roster")
        if not isinstance(roster, str) or (
            roster not in ("solo", "mixed")
            and (len(roster.split(",")) > 4 or any(h not in HEROES for h in roster.split(",")))
        ):
            raise ValueError("续训文件中的职业无效")
        if args.hero is None and roster not in ("solo", "mixed"):
            args.hero = roster
        if args.only is None:
            args.only = meta.get("only")
        if args.practice is None:
            args.practice = meta.get("practice")
        defaults.update(
            mixed=roster == "mixed",
            lang=meta.get("language"),
            preferences=meta.get("preferences", False),
            simulations=meta.get("budget") if meta.get("campaign") else DEFAULT_SIMS,
        )
        for key in ("prefix", "campaign", "ascension", "limit", "epochs", "group", "batch", "lr"):
            defaults[key] = meta.get(key)
    for key, value in defaults.items():
        if getattr(args, key) is None:
            setattr(args, key, value)
    if args.preferences or args.practice:
        args.campaign = True
    if args.practice is not None and (
        not isinstance(args.practice, str) or not args.practice or args.preferences or args.only
    ):
        raise ValueError("--practice 不能与 --preferences 或 --only 共用")
    if (
        type(args.ascension) is not int
        or not 0 <= args.ascension <= 10
        or type(args.campaign) is not bool
        or type(args.preferences) is not bool
        or args.lang not in ("zh", "en")
        or type(args.lr) not in (int, float)
        or not 0 < args.lr <= 0.1
        or args.only is not None
        and not isinstance(args.only, str)
        or not isinstance(args.prefix, str)
        or not args.prefix.isprintable()
        or not 1 <= len(args.prefix) <= 108
        or not all(
            type(v) is int and v > 0
            for v in (args.limit, args.group, args.batch, args.epochs, args.simulations)
        )
        or args.simulations > 65536
    ):
        raise ValueError("请检查训练参数或续训文件中的配置")


def snapshot_path(output, interval, previous, current):
    if interval and previous // interval < current // interval:
        return output.with_name(f"{output.stem}-{current}{output.suffix}")
    return None


def output_paths(args, start):
    """Check all paths before the first game, including future numbered snapshots."""
    used = {args.output.resolve()}
    for path in (args.metrics, args.results):
        if path:
            if path.resolve() in used or path.exists():
                raise ValueError(f"请为训练统计指定新的独立文件 {path}")
            used.add(path.resolve())
    if args.save_every:
        end = start + args.episodes
        for before in range(start, end, args.group):
            p = snapshot_path(args.output, args.save_every, before, min(before + args.group, end))
            if p and (p.exists() or p.resolve() in used):
                raise ValueError(f"快照与其他文件重名 {p}")
    for path in (args.metrics, args.results):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)


def roster_for(args, index):
    rotation = ROSTERS if args.mixed else HEROES
    return args.hero or rotation[index % len(rotation)]


def outcome(args, n, ep):
    return dict(
        episode=n + 1,
        seed=f"{args.prefix}-{n + 1}",
        hero=roster_for(args, n),
        result=ep.result,
        floor=ep.floor,
        interactions=ep.interactions or len(ep.steps),
        samples=len(ep.steps),
        simulations=ep.simulations,
    )


def train(args, install, host):
    """Collect a complete group with frozen weights before each PPO update."""
    done = total = interactions = simulations = 0
    campaign = args.campaign
    if campaign and (args.mixed or args.hero and "," in args.hero):
        raise ValueError("长期策略训练使用单人职业")
    if args.only or args.practice:
        hero = (args.only or args.practice).split(".")[0]
        if args.hero and args.hero != hero:
            raise ValueError("单专家训练需使用其对应的单人职业")
        args.hero = hero
    roster_name = args.hero or ("mixed" if args.mixed else "solo")
    if args.resume:
        model, info, optimizer = Model.read(args.resume)
        done, total = info["episodes"], info["steps"]
        interactions = info.get("interactions", total)
        simulations = info.get("simulations", 0)
        build = steam_build(install.data).get("build")
        if (
            any(type(x) is not int or x < 0 for x in (done, total, interactions, simulations))
            or build
            and info.get("build")
            and info["build"] != build
            or info.get("prefix") != args.prefix
            or info.get("roster") != roster_name
            or info.get("only") != args.only
            or info.get("practice") != args.practice
            or info.get("game") != release(install.data)
            or info.get("ascension") != args.ascension
            or info.get("language") != args.lang
            or info.get("preferences", False) != args.preferences
            or campaign
            and info.get("budget") != args.simulations
            or info.get("campaign", False) != campaign
            or not optimizer
            or args.add
        ):
            raise ValueError(
                "续训需匹配原训练版本、职业、专家、前缀、进阶、语言与搜索预算。切换任务请用 --init"
            )
    else:
        model, optimizer = (Model.load(args.init) if args.init else Model()), None
        for file in args.add:
            model = model.extend(file)
    output_paths(args, done)
    learner = Trainer(
        model,
        optimizer,
        lr=args.lr,
        only=args.only,
        campaign=campaign,
        preferences=args.preferences,
        practice=args.practice,
    )
    search = install.build(search=True) if campaign else None
    meta = {
        "game": release(install.data),
        **steam_build(install.data),
        "prefix": args.prefix,
        "roster": roster_name,
        "only": args.only,
        "practice": args.practice,
        "ascension": args.ascension,
        "language": args.lang,
        "lr": args.lr,
        "epochs": args.epochs,
        "group": args.group,
        "batch": args.batch,
        "limit": args.limit,
        "campaign": campaign,
        "preferences": args.preferences,
        "budget": args.simulations if campaign else 0,
    }
    if args.resume and info.get("init_sha256"):
        meta["init_sha256"] = info["init_sha256"]
    elif args.init:
        meta["init_sha256"] = hashlib.sha256(args.init.read_bytes()).hexdigest()
    end = done + args.episodes

    def collect(n):
        roster = roster_for(args, n)
        # Sampling and shuffling use independent streams. No environment seed
        # is provided to the policy or memory.
        seed = f"{args.prefix}-{n + 1}"
        try:
            with connect(install, host, seed, roster, args.ascension, args.lang) as engine:
                if campaign:
                    with Squad(learner.model, lambda: Worker(install, search), args.simulations) as bots:
                        return climb(
                            engine,
                            bots,
                            random.Random(0x123000 + n),
                            args.limit,
                            args.preferences,
                            args.practice,
                        )
                return rollout(engine, learner.model, random.Random(0xABC000 + n), args.limit)
        except (ValueError, RuntimeError, OSError) as exc:
            raise RuntimeError(f"{seed} ({roster}) {exc}") from exc

    def log(path):
        return path.open("x", encoding="utf-8-sig", newline="") if path else nullcontext()

    writer = None
    with log(args.metrics) as stream, log(args.results) as records, ThreadPoolExecutor(args.jobs) as pool:
        if records:
            results = csv.DictWriter(
                records,
                fieldnames="episode seed hero result floor interactions samples simulations".split(),
            )
            results.writeheader()
        while done < end:
            snapshot = snapshot_path(args.output, args.save_every, done, min(done + args.group, end))
            if snapshot and snapshot.exists():
                raise ValueError(f"快照已存在，请换一个 --output 文件名 {snapshot}")
            group = list(pool.map(collect, range(done, min(done + args.group, end))))
            samples = [
                item
                for ep in group
                for item in returns(
                    ep.steps,
                    ep.bootstrap,
                    gamma=0.997 if campaign else 0.992,
                    lam=0.97 if campaign else 0.95,
                )
            ]
            if not samples:
                stats = dict(
                    kl=0.0, clip_fraction=0.0, entropy=0.0, value_mse=0.0, updates=0, steps=0, decisions=0
                )
            else:
                stats = learner.update(samples, random.Random(0xC0DE + done), args.epochs, args.batch)
            total += len(samples)
            interactions += sum(ep.interactions or len(ep.steps) for ep in group)
            simulations += sum(ep.simulations for ep in group)
            done += len(group)
            details = dict(
                meta, episodes=done, steps=total, interactions=interactions, simulations=simulations
            )
            learner.model.save(args.output, optimizer=learner.state(), metadata=details)
            if snapshot:
                learner.model.save(snapshot, optimizer=learner.state(), metadata=details)
            if records:
                results.writerows(outcome(args, n, ep) for n, ep in enumerate(group, done - len(group)))
                records.flush()
            row = dict(
                stats,
                episodes=done,
                total_steps=total,
                interactions=interactions,
                simulations=simulations,
                avg_floor=round(mean(ep.floor for ep in group), 2),
                wins=sum(ep.result == "win" for ep in group),
                truncated=sum(ep.result == "limit" for ep in group),
            )
            if stream:
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=tuple(row))
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
            print(json.dumps(row), flush=True)
