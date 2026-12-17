"""Command line for training, evaluation, and a forward-only external agent."""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from ..client import validate
from ..install import discover
from . import DEFAULT_SIMS, STRATEGIES
from .evaluate import benchmark, emit, evaluate, openings, select
from .model import DEFAULT_MODEL, Model
from .registry import HEROES
from .search import Worker
from .team import Squad
from .training import configuration, train


def positive(s):
    value = int(s)
    if value < 1:
        raise argparse.ArgumentTypeError("请输入正整数")
    return value


def budget(s):
    n = positive(s)
    if n > 65536:
        raise argparse.ArgumentTypeError("最多可模拟 65536 次")
    return n


def parser():
    p = argparse.ArgumentParser(prog="spirepilot.ai", description="单人流派专家 · PPO 与部分可观测搜索")
    modes = p.add_subparsers(dest="mode", required=True)
    for name, help_text in (
        ("train", "训练或追加流派专家"),
        ("evaluate", "相同种子独立开局对照"),
        ("openings", "比较单人抓牌、流派成形和最终表现"),
        ("select", "按职业选择验证集表现最好的局外策略"),
        ("bench", "单个公开战斗局面的 CPU 吞吐"),
        ("experts", "查看专家清单"),
        ("info", "检查模型、断点和各职业的选牌偏好"),
        ("advise", "按行接收外部游戏的公开观察，返回建议动作"),
    ):
        cmd = modes.add_parser(name, help=help_text)
        if name != "train":
            cmd.add_argument("--model", type=Path, help="默认使用随附的单人模型")
        if name in ("experts", "info"):
            cmd.add_argument("--hero", choices=HEROES)
            continue
        cmd.add_argument("--game", help="Steam 安装目录")
        cmd.add_argument("--simulations", type=budget, default=DEFAULT_SIMS)
        if name == "advise":
            cmd.add_argument("--ai", choices=STRATEGIES, default="ppo")
            continue
        if name == "bench":
            cmd.add_argument("--repeat", type=positive, default=200)
            cmd.add_argument("--hero", choices=HEROES, default="Regent")
            continue
        if name == "openings":
            cmd.add_argument("--hero", choices=HEROES, default="Regent")
            cmd.add_argument("--rewards", type=positive, default=7, help="跟踪每局前几次卡牌奖励")
            cmd.add_argument("--runs", type=positive, default=12)
            cmd.add_argument("--csv", type=Path, help="另存逐局终局结果")
            cmd.add_argument("--candidate", type=Path, action="append", default=[])
            cmd.add_argument("--output", type=Path, required=True, help="开局统计和逐次奖励权重 JSON")
        elif name != "select":
            cmd.add_argument("--hero", help="指定职业，逗号分隔表示组队。默认各职业单人轮换")
        else:
            cmd.set_defaults(hero=None)
        cmd.add_argument("--ascension", type=int, choices=range(11), default=0)
        cmd.add_argument("--lang", choices=("zh", "en"), default="zh")
        cmd.add_argument(
            "--prefix",
            default={"train": "TRAIN", "select": "VALIDATE", "openings": "OPENING"}.get(name, "HOLDOUT"),
        )
        cmd.add_argument("--limit", type=positive, default=4000)
        cmd.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
        if name == "train":
            cmd.add_argument(
                "--campaign", action="store_true", help="固定战斗策略，训练单人选牌、路线和营火决策"
            )
            cmd.add_argument(
                "--preferences",
                action="store_true",
                default=None,
                help="固定现有策略，学习每个职业对卡牌、升级、遗物和事件选项的偏好",
            )
            cmd.add_argument("--episodes", type=positive, default=24, help="本次追加的新对局数")
            cmd.add_argument("--mixed", action="store_true", help="轮换 1–4 人队伍")
            cmd.add_argument("--output", type=Path, default=Path(".local/model.json"))
            cmd.add_argument(
                "--save-every", type=positive, help="每满指定局数，在该批结束时额外保留一份编号快照"
            )
            cmd.add_argument("--metrics", type=Path, help="把每批的训练统计写入新的 CSV 文件")
            cmd.add_argument("--results", type=Path, help="另存每局的职业、种子、楼层、终局与样本量 CSV")
            init = cmd.add_mutually_exclusive_group()
            init.add_argument("--init", type=Path, help="继承已有模型的权重，重置优化器")
            init.add_argument("--resume", type=Path, help="从同一训练任务的参数和优化器继续")
            cmd.add_argument(
                "--add", type=Path, action="append", default=[], help="追加专家 JSON 配置，可重复指定"
            )
            cmd.add_argument("--only", help="只训练该专家及其路由参数，例如 Regent.colorless")
            cmd.add_argument(
                "--practice", help="稀有流派练习，更新指定专家和对应卡牌偏好，给予首次成形奖励"
            )
            cmd.add_argument("--group", type=positive, default=12, help="每批固定策略采集的局数")
            cmd.add_argument("--epochs", type=positive, default=3)
            cmd.add_argument("--batch", type=positive, default=192)
            cmd.add_argument("--lr", type=float, default=0.004)
            # The saved settings of a resumed run take priority over defaults,
            # never over explicit arguments.
            cmd.set_defaults(
                prefix=None,
                campaign=None,
                ascension=None,
                lang=None,
                limit=None,
                epochs=None,
                group=None,
                batch=None,
                lr=None,
                simulations=None,
                mixed=None,
            )
        if name == "evaluate":
            cmd.add_argument("--runs", type=positive, default=3, help="每个角色每种策略的局数")
            cmd.add_argument("--strategies", default="heuristic,ppo,mcts,hybrid")
            cmd.add_argument("--against", type=Path, help="使用相同策略额外对照另一份模型")
            cmd.add_argument("--csv", type=Path, help="逐局结果，不覆盖现有文件")
        if name == "select":
            cmd.add_argument("--runs", type=positive, default=12)
            cmd.add_argument("--csv", type=Path)
            cmd.add_argument("--candidate", type=Path, action="append", required=True)
            cmd.add_argument("--output", type=Path, required=True)
    return p


def advise(args):
    """One process per run. Call reset before a new run. Only stdin/stdout."""
    worker = None
    if args.ai in ("mcts", "hybrid"):
        install = discover(args.game)
        assembly = install.build(search=True)

        def worker():
            return Worker(install, assembly)

    with Squad(Model.load(args.model), worker, args.simulations) as bots:
        for line in sys.stdin:
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    raise ValueError("expected an object")
                if msg.get("op") == "reset":
                    bots.memory.clear()
                    emit({"reset": True})
                    continue
                frame = msg["frame"]
                obs = bots.observe(frame)
                if frame["kind"] == "done":
                    bots.memory.clear()
                    emit({"done": True})
                    continue
                decision = bots.decide(obs, args.ai)
                emit(
                    dict(
                        id=frame.get("id"),
                        seat=frame["seat"],
                        pick=validate(frame, decision.picks),
                        profile=bots.describe(obs),
                        simulations=decision.simulations,
                        visits=decision.visits,
                    )
                )
            except (KeyError, TypeError, ValueError, RuntimeError, IndexError, AttributeError) as exc:
                emit({"error": str(exc)[:280]})


def inspect_model(path, hero=None):
    model, meta, optimizer = Model.read(path)
    emit(
        {
            "metadata": meta,
            "parameters": sum(map(len, model.params.values())),
            "fingerprint": model.fingerprint(),
            "resumable": bool(optimizer),
            "updates": optimizer.get("updates") if optimizer else None,
        }
    )
    for h, group in model.styles.items():
        if hero and h != hero:
            continue
        counts = {}
        scores = {}
        for key, row in model.params.items():
            if key.startswith("pick/" + h + "/"):
                _, _, family, name = key.split("/", 3)
                counts[family] = counts.get(family, 0) + 1
                if family == "card":
                    scores[name] = round(row[0], 4)
        ordered = sorted(scores.items(), key=lambda pair: (-abs(pair[1]), pair[0]))
        emit(
            {
                "hero": h,
                "experts": [e.label for e in group],
                "preferences": counts,
                "largest_card_adjustments": dict(ordered[:8]),
            }
        )


def main():
    p = parser()
    args = p.parse_args()
    if args.mode == "info":
        return inspect_model(args.model or DEFAULT_MODEL, args.hero)
    if args.mode == "experts":
        model = Model.load(args.model)
        for hero, group in model.styles.items():
            if not args.hero or hero == args.hero:
                emit(dict(hero=hero, experts=[s.export() for s in group]))
        return
    if args.mode == "advise":
        return advise(args)
    if args.mode == "train":
        configuration(args)
        if not math.isfinite(args.lr) or not 0 < args.lr <= 0.1:
            p.error("学习率需大于 0 且不超过 0.1")
        if args.mixed and (args.hero or args.only):
            p.error("--mixed 不能与 --hero 或 --only 同时使用")
        if args.output.exists() and not (args.resume and args.resume.resolve() == args.output.resolve()):
            p.error("模型文件已存在，请用 --resume 续训或指定新 --output")
    if args.mode == "evaluate" and any(k not in STRATEGIES for k in args.strategies.split(",")):
        p.error("可选策略为 " + ", ".join(STRATEGIES))
    if args.mode in ("select", "openings") and (
        args.output.exists() or args.csv and args.csv.resolve() == args.output.resolve()
    ):
        p.error("请选择新输出文件")
    if args.hero and (len(args.hero.split(",")) > 4 or any(h not in HEROES for h in args.hero.split(","))):
        p.error("请输入 1–4 个可用职业 " + ", ".join(HEROES))
    install = discover(args.game)
    host = install.build()
    return dict(train=train, evaluate=evaluate, bench=benchmark, select=select, openings=openings)[
        args.mode
    ](args, install, host)


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf8")
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"SpirePilot AI · {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
