"""Build a self-contained offline report from paired solo evaluation records."""

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

from .model import DEFAULT_MODEL, Model
from .openings import summarize
from .registry import HEROES, Style


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def settings(rows):
    """Older evaluation exports have no provenance. Check every available field."""

    def unique(field, group):
        values = {str(r[field]) for r in group if r.get(field) not in ("", None)}
        if len(values) > 1:
            raise ValueError(f"评测参数不一致 {field}")
        return next(iter(values), None)

    result = {k: unique(k, rows) for k in ("game", "build", "branch", "ascension", "language")}
    result["budget"] = unique("budget", [r for r in rows if str(r.get("budget", 0)) != "0"])
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["strategy"]].append(r)
    for group in grouped.values():
        unique("policy", group)
        unique("fingerprint", group)
    return result


def comparison(rows, reference):
    """Cluster by seed: six heroes playing one map are not independent samples."""
    deltas = defaultdict(list)
    counts = Counter()
    for key, floor in rows.items():
        diff = floor - reference[key]
        counts["above" if diff > 0 else "below" if diff < 0 else "tie"] += 1
        deltas[key[1]].append(diff)
    by_seed = [mean(deltas[key]) for key in sorted(deltas)]
    rng = random.Random(20261217)
    bounds = None
    if len(by_seed) >= 10:
        boot = sorted(sum(rng.choices(by_seed, k=len(by_seed))) / len(by_seed) for _ in range(2000))
        bounds = [round(boot[49], 2), round(boot[1949], 2)]
    return dict(
        change=round(mean(by_seed), 2),
        interval=bounds,
        above=counts["above"],
        below=counts["below"],
        ties=counts["tie"],
    )


def paired(rows, reference=()):
    groups = defaultdict(dict)
    for row in rows:
        identity = (row["hero"], row["seed"])
        if identity[0] not in HEROES:
            raise ValueError("报告只接受单人数据")
        group = groups[row["strategy"]]
        if identity in group or row["result"] not in ("win", "loss"):
            raise ValueError("对照中存在重复对局、错误或截断")
        group[identity] = row
    if not groups:
        raise ValueError("没有完整的评测对局")
    if reference:
        if "reference" in groups or any(r["strategy"] != "hybrid" for r in reference):
            raise ValueError("额外对照只接受一份 hybrid 评估结果")
        return paired([*rows, *(dict(row, strategy="reference") for row in reference)])
    config = settings(rows)
    keys = set(next(iter(groups.values())))
    if any(set(g) != keys for g in groups.values()):
        raise ValueError("各个策略必须覆盖完全相同的职业和种子")
    heroes = [h for h in HEROES if any(key[0] == h for key in keys)]
    seeds = {k[1] for k in keys}
    if len(keys) != len(seeds) * len(heroes):
        raise ValueError("各个职业的种子集合不一致")
    summary = {}
    for h in ("all", *heroes):
        series = {}
        for strategy, group in groups.items():
            sample = {key: r for key, r in group.items() if h == "all" or h == key[0]}
            floors = {key: int(r["floor"]) for key, r in sample.items()}
            values = list(floors.values())
            stats = dict(
                n=len(values),
                floor=round(mean(values), 2),
                median=median(values),
                best=max(values),
                act2=sum(int(r["act"]) >= 2 for r in sample.values()),
                act3=sum(int(r["act"]) >= 3 for r in sample.values()),
                wins=sum(r["result"] == "win" for r in sample.values()),
            )
            if "hybrid" in groups and strategy != "hybrid":
                stats["compared"] = comparison(
                    {k: int(groups["hybrid"][k]["floor"]) for k in sample}, floors
                )
            series[strategy] = stats
        summary[h] = series
    return dict(
        heroes=heroes, summary=summary, runs=len(keys) * len(groups), seeds=len(seeds), settings=config
    )


def history(rows):
    stages = defaultdict(list)
    for row in rows:
        stages[row.get("stage", "train")].append(row)
    result = []
    for name, group in stages.items():
        last = group[-1]
        episodes = [int(r["episodes"]) for r in group]
        if episodes != sorted(set(episodes)) or sum(int(r["steps"]) for r in group) != int(
            last["total_steps"]
        ):
            raise ValueError("训练记录需从第一批开始，按顺序包含每一批")
        result.append(
            dict(
                name=name,
                episodes=episodes[-1],
                interactions=int(last["interactions"]),
                samples=int(last["total_steps"]),
                wins=sum(int(r["wins"]) for r in group),
                truncated=sum(int(r["truncated"]) for r in group),
                curve=[float(r["avg_floor"]) for r in group],
            )
        )
    return result


def recheck(primary, extra):
    """Additional hybrid-only runs never enter the paired comparisons."""
    if any(r["strategy"] != "hybrid" for r in extra):
        raise ValueError("复测文件应只包含 hybrid 的结果")
    if {r["seed"] for r in primary} & {r["seed"] for r in extra}:
        raise ValueError("复测的种子与原评测重复")
    settings([*primary, *extra])
    stats = paired(extra)
    if set(stats["heroes"]) != {r["hero"] for r in primary}:
        raise ValueError("复测与原评测的职业不一致")
    for h, series in stats["summary"].items():
        series["hybrid"]["examples"] = [
            dict(hero=r["hero"], seed=r["seed"])
            for r in extra
            if r["result"] == "win" and h in ("all", r["hero"])
        ][:5]
    return stats["summary"]


def builds(data):
    """Cross-check opening totals against individual results before rendering."""
    h = data["hero"]
    if h not in HEROES or not data["summary"]:
        raise ValueError("流派对照缺少职业或模型")
    styles = {}
    for row in data["summary"]:
        group = [Style(h + ".open", "均衡过渡")]
        group.extend(Style(s["id"], s["label"]) for s in row["styles"])
        if any(e.hero != h for e in group) or row["strategy"] in styles:
            raise ValueError("流派的职业不匹配或模型编号重复")
        styles[row["strategy"]] = group
    runs, scores = data["stories"], defaultdict(dict)
    for story in runs:
        scores[story["strategy"]][(h, story["seed"])] = story["floor"]
    if scores.keys() != styles.keys() or "base" not in scores:
        raise ValueError("开局样本与模型清单不匹配")
    totals = {r["strategy"]: r for r in summarize(runs, styles)}
    for row in data["summary"]:
        key = row["strategy"]
        if any(row[k] != v for k, v in totals[key].items()):
            raise ValueError("开局汇总与实际样本不一致")
        row["compared"] = comparison(scores[key], scores["base"])
    return data


def main():
    p = argparse.ArgumentParser(description="生成离线单人评测报告")
    p.add_argument("--csv", type=Path, required=True)
    p.add_argument("--reference", type=Path, help="可选的同种子 hybrid 旧模型对照")
    p.add_argument("--reference-name", default="对照模型", help="对照组显示名称")
    p.add_argument("--recheck", type=Path, help="可选的另一组种子上的 hybrid 单独复测 CSV")
    p.add_argument("--metrics", type=Path)
    p.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    p.add_argument("--stories", type=Path, help="可选的抓牌前后公开权重摘要")
    p.add_argument("--openings", type=Path, help="可选的 openings 单职业流派对照 JSON")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    try:
        model, meta, _ = Model.read(args.model)
        primary = table(args.csv)
        data = paired(primary, table(args.reference) if args.reference else ())
        config = data["settings"]
        identity = {
            r["fingerprint"]
            for r in primary
            if r.get("strategy") in ("ppo", "hybrid") and r.get("fingerprint")
        }
        if identity and identity != {model.fingerprint()}:
            raise ValueError("评测使用了不同权重。请通过 --model 指定对应的模型文件")
        data.update(
            referenceName=args.reference_name,
            recheck=recheck(primary, table(args.recheck)) if args.recheck else None,
            game=config["game"] or meta.get("game"),
            build=config["build"] or meta.get("build"),
            budget=config["budget"] or meta.get("budget"),
            experts=sum(len(g) for g in model.styles.values()),
            selected=meta.get("selected", {}),
            history=history(table(args.metrics)) if args.metrics else [],
            openings=builds(json.loads(args.openings.read_text(encoding="utf8")))
            if args.openings
            else None,
            stories=json.loads(args.stories.read_text(encoding="utf8")) if args.stories else [],
        )
        content = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        content = content.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
        page = Path(__file__).with_name("report.html").read_text(encoding="utf8")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf8") as out:
            out.write(page.replace("<!--REPORT_DATA-->", content))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
    print(args.output)


if __name__ == "__main__":
    main()
