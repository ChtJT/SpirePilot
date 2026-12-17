"""Paired, fresh-run evaluation and repeatable CPU search microbenchmark."""

import csv
import hashlib
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from itertools import product
from statistics import mean, median

from ..client import connect
from ..install import release, steam_build
from ..policy import choose
from .model import DEFAULT_MODEL, Model
from .openings import Opening, summarize
from .registry import HEROES
from .search import Worker
from .team import Squad


def emit(row):
    print(json.dumps(row, ensure_ascii=False), flush=True)


def percentile(samples, q):
    return sorted(samples)[max(0, math.ceil(len(samples) * q) - 1)] if samples else 0.0


def benchmark(args, install, host):
    model = Model.load(args.model)
    dll = install.build(search=True)
    with Squad(model, lambda: Worker(install, dll), args.simulations) as bots:
        with connect(install, host, "BENCH-1", args.hero, 0, "zh") as engine:
            for _ in range(100):
                f = engine.read()
                if f["kind"] == "done":
                    break
                obs = bots.observe(f)
                if f["kind"] == "battle" and len(f["choices"]) >= 3:
                    break
                engine.answer(f, choose(f))
            else:
                raise RuntimeError("未找到可测战斗场景")
            if f["kind"] != "battle":
                raise RuntimeError("未找到可测战斗场景")
        # The engine has already exited. Only a public observation is left.
        for _ in range(8):
            bots.decide(obs, "hybrid")
        wall, core = [], []
        for _ in range(args.repeat):
            start = time.perf_counter()
            decision = bots.decide(obs, "hybrid")
            wall.append((time.perf_counter() - start) * 1000)
            core.append(decision.elapsed_ms)
        emit(
            dict(
                hero=args.hero,
                game=release(install.data),
                **steam_build(install.data),
                repeat=args.repeat,
                simulations=args.simulations,
                actions=len(f["choices"]),
                nodes=decision.nodes,
                reveals=decision.branches,
                core_simulations_per_second=round(args.simulations * 1000 / mean(core)),
                end_to_end_simulations_per_second=round(args.simulations * 1000 / mean(wall)),
                median_ms=round(median(wall), 3),
                p95_ms=round(percentile(wall, 0.95), 3),
            )
        )


def evaluate(args, install, host):
    strategies = tuple(dict.fromkeys(args.strategies.split(",")))
    model = Model.load(args.model)
    models = {k: model for k in strategies}
    if args.against:
        if len(strategies) != 1 or strategies[0] not in ("ppo", "hybrid"):
            raise ValueError("--against 请配合单一的 --strategies ppo 或 hybrid")
        models["reference"] = Model.load(args.against)
    modes = {key: strategies[0] if key == "reference" else key for key in models}
    rows = _matched(args, install, host, models, modes)
    # Do not let a truncated run masquerade as a completed experiment.
    return int(any(r["result"] not in ("win", "loss") for r in rows))


def _matched(args, install, host, models, modes, openings=None):
    search = install.build(search=True) if {"hybrid", "mcts"}.intersection(modes.values()) else None
    roster = (args.hero,) if args.hero else HEROES
    seeds = [f"{args.prefix}-{n + 1}" for n in range(args.runs)]
    cases = product(seeds, roster, models)
    version = dict(game=release(install.data), **steam_build(install.data))
    settings = {}
    for key, model in models.items():
        mode = modes[key]
        policy = Model(model.styles) if mode == "mcts" else model
        settings[key] = dict(
            **version,
            language=args.lang,
            ascension=args.ascension,
            policy=mode,
            budget=args.simulations if mode in ("hybrid", "mcts") else 0,
            fingerprint=policy.fingerprint() if mode != "heuristic" else "",
        )
    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)

    def play(case):
        seed, hero, key = case
        strategy = modes[key]
        trace = Opening(models[key], hero, args.rewards) if openings is not None else None
        elapsed, total = [], 0
        row = dict(seed=seed, hero=hero, strategy=key, **settings[key])
        try:
            with (
                Squad(models[key], lambda: Worker(install, search), args.simulations) as bots,
                connect(install, host, seed, hero, args.ascension, args.lang) as engine,
            ):
                for step in range(args.limit + 1):
                    f = engine.read()
                    if f["kind"] == "done" or step == args.limit:
                        if trace:
                            trace.observe(bots.observe(f))
                        result = (
                            ("win" if f["detail"]["won"] else "loss") if f["kind"] == "done" else "limit"
                        )
                        record = dict(
                            row,
                            result=result,
                            act=f["act"],
                            floor=f["floor"],
                            steps=step,
                            searches=len(elapsed),
                            simulations=total,
                            median_ms=round(median(elapsed), 4) if elapsed else 0,
                            p95_ms=round(percentile(elapsed, 0.95), 4),
                            error="",
                        )
                        if trace and result != "limit":
                            record["opening"] = trace.result(record)
                        return record
                    start = time.perf_counter()
                    observation = bots.observe(f)
                    if trace:
                        trace.observe(observation)
                    decision = bots.decide(observation, strategy)
                    if trace:
                        trace.draft(observation, decision.picks)
                    if decision.simulations:
                        total += decision.simulations
                        elapsed.append((time.perf_counter() - start) * 1000)
                    engine.answer(f, decision.picks)
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            return dict(row, result="error", error=str(exc)[:300])

    with (
        args.csv.open("x", encoding="utf-8-sig", newline="") if args.csv else nullcontext() as out,
        ThreadPoolExecutor(args.jobs) as pool,
    ):
        if out:
            writer = csv.DictWriter(
                out,
                fieldnames=(
                    "seed hero strategy result act floor steps searches simulations median_ms p95_ms error "
                    "game branch build language ascension policy budget fingerprint"
                ).split(),
            )
            writer.writeheader()
        records = []
        for row in pool.map(play, cases):
            if "opening" in row:
                openings.append(row.pop("opening"))
            if out:
                writer.writerow(row)
                out.flush()
            if row["result"] == "error":
                emit(row)
            records.append(row)
    for hero in (*roster, "all") if len(roster) > 1 else roster:
        for key in models:
            group = [r for r in records if r["strategy"] == key and (hero == "all" or hero == r["hero"])]
            floors = [r["floor"] for r in group if r["result"] in ("win", "loss")]
            emit(
                dict(
                    hero=hero,
                    strategy=key,
                    runs=len(group),
                    wins=sum(r["result"] == "win" for r in group),
                    errors=sum(r["result"] == "error" for r in group),
                    limits=sum(r["result"] == "limit" for r in group),
                    avg_floor=round(mean(floors), 2) if floors else None,
                    median_floor=median(floors) if floors else None,
                    best=max(floors, default=0),
                )
            )
    return records


def combine(models, records):
    """Copy whole, independent campaign heads. No retraining on validation data."""
    base = models["base"]
    params, chosen = base.params.copy(), {}

    def shared(model):
        return {k: v for k, v in model.params.items() if not k.startswith(("run/", "pick/"))}

    for model in models.values():
        if base.styles != model.styles or shared(model) != shared(base):
            raise ValueError("候选模型的流派和战斗参数必须相同")
    for hero in HEROES:
        grades = {}
        keys = None
        for key in models:
            rows = [r for r in records if r["hero"] == hero and r["strategy"] == key]
            seeds = {r["seed"] for r in rows}
            if (
                not seeds
                or len(seeds) != len(rows)
                or keys is not None
                and seeds != keys
                or any(r["result"] not in ("win", "loss") for r in rows)
            ):
                raise ValueError("对照组不完整或出现中断，未导出模型")
            keys = seeds
            grades[key] = (sum(r["result"] == "win" for r in rows), sum(r["floor"] for r in rows))
        chosen[hero] = max(grades, key=grades.get)
        part = "run/" + hero
        prefix = "pick/" + hero + "/"
        owner = models[chosen[hero]]
        params[part] = owner.params[part]
        params = {k: v for k, v in params.items() if not k.startswith(prefix)}
        params.update({k: v for k, v in owner.params.items() if k.startswith(prefix)})
    return Model(base.styles, params), chosen


def select(args, install, host):
    paths = {"base": args.model or DEFAULT_MODEL}
    for i, path in enumerate(args.candidate, 1):
        paths["candidate" + str(i)] = path
    models = {}
    info = {}
    for key, path in paths.items():
        models[key], meta, _ = Model.read(path)
        info[key] = dict(
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            episodes=meta.get("episodes"),
            steps=meta.get("steps"),
            prefix=meta.get("prefix"),
        )
        if meta.get("prefix") == args.prefix:
            raise ValueError("验证集前缀与训练集相同")
    rows = _matched(args, install, host, models, dict.fromkeys(models, "hybrid"))
    model, selected = combine(models, rows)
    model.save(
        args.output,
        metadata={
            "game": release(install.data),
            **steam_build(install.data),
            "roster": "solo",
            "validation": args.prefix,
            "seeds_per_hero": args.runs,
            "ascension": args.ascension,
            "language": args.lang,
            "budget": args.simulations,
            "selected": selected,
            "candidates": info,
        },
    )
    emit({"selected": selected, "path": str(args.output)})


def openings(args, install, host):
    paths = [args.model or DEFAULT_MODEL, *args.candidate]
    models, labels = {}, {}
    for i, path in enumerate(paths):
        model, meta, _ = Model.read(path)
        if meta.get("prefix") == args.prefix:
            raise ValueError("开局评测的种子前缀与训练相同")
        key = "base" if not i else f"candidate{i}"
        models[key] = model
        label = path.stem if i or args.model else "随包模型"
        practice = meta.get("practice")
        target = next((e for e in model.styles[args.hero] if e.id == practice), None)
        labels[key] = dict(
            name=target.label + "专项" if target else label,
            practice=practice,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            episodes=meta.get("episodes"),
        )
    examples = []
    rows = _matched(args, install, host, models, dict.fromkeys(models, "hybrid"), examples)
    if len(rows) != len(examples):
        raise ValueError("存在引擎错误或截断，未生成开局对照")
    stats = summarize(examples, {k: v.styles[args.hero] for k, v in models.items()})
    for row in stats:
        row.update(labels[row["strategy"]])
        emit(row)
    data = dict(
        hero=args.hero,
        game=release(install.data),
        **steam_build(install.data),
        rewards=args.rewards,
        prefix=args.prefix,
        simulations=args.simulations,
        ascension=args.ascension,
        summary=stats,
        stories=examples,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        out.write("\n")
