"""Run with python -m spirepilot."""

import argparse
import json
import secrets
import subprocess
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

from .ai import DEFAULT_SIMS, STRATEGIES
from .ai.model import Model
from .ai.search import Worker
from .ai.team import Squad
from .client import connect
from .install import discover, release, steam_build
from .room import DEFAULT_LIMIT, HEROES, Room
from .server import serve
from .terminal import Terminal


def emit(data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def play(args, factory, seed, log, agents):
    ui = Terminal(args.lang)
    simulations = 0
    with factory(seed, args.hero) as engine, agents() as bots:
        for step in range(args.limit + 1):
            frame = engine.read()
            done = frame["kind"] == "done"
            report = {}
            if done or step == args.limit:
                outcome = ("win" if frame["detail"]["won"] else "loss") if done else "limit"
                if args.mode == "play":
                    ui.render(frame)
                picks = None
            elif args.mode == "play":
                if len(frame["party"]) > 1:
                    print(f"▶ P{frame['seat']} · {frame['party'][frame['seat']-1]['hero']}")
                picks = ui.ask(frame)
            else:
                observation = bots.observe(frame)
                decision = bots.decide(observation, args.ai)
                picks = decision.picks
                simulations += decision.simulations
                if log:
                    report = dict(profile=bots.describe(observation), strategy=args.ai,
                                  simulations=decision.simulations, visits=decision.visits)
            if log:
                log.write(json.dumps({"seed": seed, "frame": frame, "pick": picks, **report}, ensure_ascii=False) + "\n")
                log.flush()
            if picks is None:
                summary = [{k: p[k] for k in ("seat", "hero", "hp", "maxHp", "gold", "deckSize")}
                           for p in frame["party"]]
                return {"seed": seed, "result": outcome, "steps": step,
                        "floor": frame["floor"], "act": frame["act"], "party": summary,
                        "strategy": getattr(args,"ai",None), "simulations": simulations}
            engine.answer(frame, picks)


def replay(path, lang):
    ui = Terminal(lang)
    with path.open(encoding="utf8") as stream:
        for n, line in enumerate(stream, 1):
            row = json.loads(line)
            frame = row["frame"]
            ui.render(frame)
            print(f"#{n}  {row['seed']}  P{frame['seat']}  →",
                  ", ".join(str(i + 1) for i in row["pick"]) if row["pick"] is not None else "—")


def main():
    parser = argparse.ArgumentParser(prog="spirepilot", description="Slay the Spire 2 · 终端与局域网合作")
    modes = parser.add_subparsers(dest="mode", required=True)
    for name, help_text in [("doctor", "检查环境并试跑适配器"), ("room", "创建浏览器合作房间"),
                            ("play", "终端手动操作"), ("auto", "本地 AI 跑局"), ("replay", "离线查看记录")]:
        cmd = modes.add_parser(name, help=help_text)
        if name != "doctor":
            cmd.add_argument("--lang", choices=("zh", "en"), default="zh", help="游戏文本语言")
        if name == "replay":
            cmd.add_argument("path", type=Path)
            continue
        cmd.add_argument("--game", help="游戏安装目录或数据目录")
        if name == "doctor":
            continue
        cmd.add_argument("--seed", default=secrets.token_hex(4).upper())
        cmd.add_argument("--ascension", type=int, choices=range(11), default=0)
        cmd.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="操作步数上限，默认 %(default)s")
        if name in ("room","auto"):
            cmd.add_argument("--ai", choices=STRATEGIES,default="hybrid",help="默认 %(default)s")
            cmd.add_argument("--model",type=Path,help="默认使用随附的单人模型")
            cmd.add_argument("--simulations",type=int,default=DEFAULT_SIMS,help="战斗搜索预算")
        if name == "room":
            cmd.add_argument("--open", action="store_true", help="在默认浏览器打开房主页面")
            cmd.add_argument("--bind", help="监听地址，默认使用本机局域网 IP")
            cmd.add_argument("--port", type=int, default=8765)
            cmd.add_argument("--seats", type=int, choices=(1, 2, 3, 4), default=4)
        else:
            cmd.add_argument("--hero", default="Ironclad", help="逗号分隔 1–4 个角色 " + ", ".join(HEROES))
            cmd.add_argument("--record", type=Path, help="保存 JSONL，不覆盖已有文件")
            if name == "auto":
                cmd.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    if args.mode == "replay":
        replay(args.path, args.lang)
        return 0
    if getattr(args, "limit", 1) < 1 or getattr(args, "runs", 1) < 1:
        parser.error("--limit and --runs must be positive")
    if args.mode == "room" and not 0 <= args.port <= 65535:
        parser.error("--port must be 0–65535")
    if not 1 <= getattr(args, "simulations",1) <= 65536:
        parser.error("--simulations must be 1–65536")
    install = discover(args.game)
    host = install.build()
    if args.mode == "doctor":
        with connect(install, host, "CHECK", "Ironclad", 0, "zh") as game:
            frame = game.read()
        emit({"game": str(install.data), "version": release(install.data), **steam_build(install.data),
              "runtime": install.dotnet or "game", "host": str(host),
              "firstDecision": frame["kind"]})
        return 0

    def factory(seed, party):
        return connect(install, host, seed, party, args.ascension, args.lang)

    model = Model.load(args.model) if args.mode in ("room","auto") else None
    search = (install.build(search=True) if args.mode=="room" or
              getattr(args, "ai",None) in ("mcts","hybrid") else None)

    def agents():
        return Squad(model,lambda:Worker(install,search),getattr(args,"simulations",DEFAULT_SIMS))

    if args.mode == "room":
        if not args.seed.isprintable() or not 1 <= len(args.seed) <= 128:
            parser.error("房间种子需为 1–128 个可见字符")
        settings = {"game": release(install.data), "language": args.lang, "ascension": args.ascension}
        room = Room(args.seats,args.seed,factory,max_steps=args.limit,settings=settings,
                    strategy=args.ai,agents=agents,build=steam_build(install.data))
        room.style_names = {hero:[s.label for s in group if not s.generalist]
                            for hero,group in model.styles.items()}
        serve(room, args.bind, args.port, args.open)
        return 0

    counts = Counter()
    runs = getattr(args, "runs", 1)
    with (args.record.open("x", encoding="utf8") if args.record else nullcontext()) as log:
        for n in range(runs):
            seed = args.seed if n == 0 else f"{args.seed}-{n+1}"
            try:
                result = play(args, factory, seed, log, agents)
            except (RuntimeError, OSError, ValueError) as exc:
                result = {"seed": seed, "result": "error", "message": str(exc)}
            counts[result["result"]] += 1
            emit(result)
    if runs > 1:
        emit({"runs": runs, "counts": counts})
    return int(bool(counts["error"]))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf8")
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\n已退出 / Closed", file=sys.stderr)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, KeyError) as exc:
        print(f"SpirePilot · {exc}", file=sys.stderr)
        sys.exit(1)
