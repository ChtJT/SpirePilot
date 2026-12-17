"""One authoritative engine per room. All seat and turn changes share the same lock."""

import secrets
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .ai import STRATEGIES
from .ai.registry import HEROES
from .ai.team import Squad
from .checkpoint import Checkpoint, Refused, stamp
from .client import validate
from .policy import choose

DEFAULT_LIMIT = 12_000


class InvalidToken(Refused):
    """The browser no longer owns its saved seat."""


@dataclass
class Seat:
    hero: str
    strategy: str = "heuristic"
    name: str = ""
    token: str = ""
    bot: bool = False
    last_seen: float = 0
    generation: int = 0
    stop_at_reward: bool = False

    @property
    def online(self):
        return bool(self.token) and time.monotonic() - self.last_seen < 12

    def public(self):
        return {"hero": self.hero, "name": self.name, "bot": self.bot, "stopAtReward": self.stop_at_reward,
                "strategy": self.strategy, "claimed": bool(self.token), "online": self.online}


class Room:
    def __init__(self, size, seed, factory, *, ai_delay=.55, max_steps=DEFAULT_LIMIT,
                 settings=None, strategy="heuristic", agents=Squad, build=None):
        if not 1 <= size <= 4:
            raise ValueError("Room size must be 1–4")
        if strategy not in STRATEGIES:
            raise ValueError("Unknown AI strategy")
        self.agents = agents
        self.seats = [Seat(hero, strategy) for hero in HEROES[:size]]
        self.invite = secrets.token_urlsafe(12)
        self.owner = secrets.token_urlsafe(24)
        self.seed = seed
        self.settings = dict(settings or {})
        self.build = dict(build or {})
        self.style_names = {}
        self.checkpoint = None
        self.moves = []
        self.factory = factory
        self.max_steps = max_steps
        self.ai_delay = ai_delay
        self.cv = threading.Condition()
        self.status = "lobby"
        self.frame = self.reply = None
        self.profile = None
        self.history = deque(maxlen=10)
        self.error = ""
        self.ai_error = ""
        self.stopping = False
        self.thread = self.engine = None
        self.game = self.revision = 0

    def _touch(self):
        self.revision += 1
        self.cv.notify_all()

    def _identify(self, token):
        if not token or not isinstance(token, str):
            raise InvalidToken("请使用房间邀请链接")
        for i, seat in enumerate(self.seats):
            if seat.token == token:
                seat.last_seen = time.monotonic()
                return i
        if token == self.owner:
            return 0
        if token == self.invite:
            return None
        raise InvalidToken("房间凭证无效，请重新加入")

    def _join(self, index, data):
        name = data.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 16 or not name.isprintable():
            raise Refused("昵称需为 1–16 个可见字符")
        if self.status == "lobby" and self.checkpoint:
            if index is None:
                index = self._seat_index(data)
                if self.seats[index].token:
                    raise Refused("该席位已有队友")
        elif self.status == "lobby":
            if index is None:
                index = next((i for i in range(1, len(self.seats)) if not self.seats[i].token), None)
            if index is None:
                raise Refused("房间已满")
            hero = data.get("hero")
            if hero not in HEROES:
                raise Refused("角色无效")
            self.seats[index].hero = hero
        elif self.status == "playing" and index is None:
            # An invitation can only claim an unoccupied AI, never a disconnected human.
            index = self._seat_index(data)
            if (index == 0 or self.seats[index].token or not self.seats[index].bot
                    or type(data.get("game")) is not int or data["game"] != self.game):
                raise Refused("席位已被占用或本局已结束")
        else:
            raise Refused("本局已开始")
        seat = self.seats[index]
        if not seat.token:
            seat.token = self.owner if index == 0 else secrets.token_urlsafe(24)
        seat.name, seat.bot, seat.last_seen = name.strip(), False, time.monotonic()
        seat.generation += 1
        self._touch()
        return {"token": seat.token, "seat": index + 1}

    def _seat_index(self, data):
        n = data.get("seat")
        if type(n) is not int or not 1 <= n <= len(self.seats):
            raise Refused("席位无效")
        return n - 1

    def _release(self, index, data):
        target = self._seat_index(data)
        seat = self.seats[target]
        if (target == 0 or not seat.token or index not in (0, target)
                or self.status not in ("lobby", "playing")
                or index == 0 and self.status == "playing" and seat.online):
            raise Refused("无法释放此席位")
        # Preserve the object and hero so a pending turn can continue with AI.
        seat.token, seat.last_seen = "", 0
        seat.bot = self.status == "playing"
        seat.name = f"AI · P{target + 1}" if seat.bot else ""
        seat.generation += 1

    def _start(self, autoplay=False):
        if type(autoplay) is not bool or autoplay and len(self.seats) != 1:
            raise Refused("自动远征仅限单人模式")
        self.seats[0].bot = autoplay
        for i, seat in enumerate(self.seats, 1):
            if not seat.token:
                seat.name = f"AI · P{i}"
                seat.bot = True
        self.status = "loading"
        self.game += 1
        self.thread = threading.Thread(target=self._run, name="SpirePilot engine", daemon=True)
        self.thread.start()

    def _restart(self):
        self.status = "lobby"
        self.frame = self.reply = None
        self.profile = None
        self.error = ""
        self.history.clear()
        self.ai_error = ""
        self.moves.clear()
        self.checkpoint = None
        self.seed = secrets.token_hex(4).upper()
        for seat in self.seats:
            seat.bot = False
            seat.stop_at_reward = False
            if not seat.token:
                seat.name = ""

    def request(self, data):
        with self.cv:
            if self.stopping:
                raise Refused("房间已关闭")
            index = self._identify(data.get("token"))
            op = data.get("op")
            if op == "state":
                return self._snapshot(index, data.get("since"))
            if op == "join":
                return self._join(index, data)
            if index is None or not self.seats[index].token:
                raise Refused("请先加入房间")
            if op == "save" and index == 0 and self.status == "playing" and self.reply is None:
                return Checkpoint(self.seed, tuple(s.hero for s in self.seats), tuple(self.moves),
                                  stamp(self.frame)).export(self.settings)
            if op == "restore" and index == 0 and self.status == "lobby" and not self.checkpoint:
                self.checkpoint = Checkpoint.load(data.get("file"), self.settings, len(self.seats),
                                                  HEROES, self.max_steps)
                self.seed = self.checkpoint.seed
                for seat, hero in zip(self.seats, self.checkpoint.heroes):
                    seat.hero = hero
            elif op == "clear" and index == 0 and self.status == "lobby" and self.checkpoint:
                self._restart()
            elif op == "start" and index == 0 and self.status == "lobby":
                self._start(data.get("autoplay",False))
            elif op == "restart" and index == 0 and self.status in ("done", "error"):
                self._restart()
            elif op == "configure" and index == 0 and self.status == "lobby" and not self.checkpoint:
                target = self._seat_index(data)
                if self.seats[target].token or data.get("hero") not in HEROES:
                    raise Refused("只可设置空位的角色")
                self.seats[target].hero = data["hero"]
            elif op == "release":
                self._release(index, data)
            elif op == "strategy" and self.status in ("lobby", "playing"):
                target = self._seat_index(data)
                seat = self.seats[target]
                if index not in (0, target) or data.get("strategy") not in STRATEGIES:
                    raise Refused("无权修改该席位或策略无效")
                seat.strategy = data["strategy"]
                seat.generation += 1
            elif op == "bot" and self.status == "playing":
                target = self._seat_index(data)
                if index not in (0, target):
                    raise Refused("只能管理自己的席位")
                seat = self.seats[target]
                if not seat.token or type(data.get("enabled")) is not bool:
                    raise Refused("托管设置无效")
                pause = data.get("stopAtReward",False)
                if type(pause) is not bool or pause and (len(self.seats)!=1 or not data["enabled"]):
                    raise Refused("抓牌时暂停仅限单人托管")
                seat.stop_at_reward = pause
                seat.bot = data["enabled"]
                seat.generation += 1
            elif op == "act" and self.status == "playing" and self.frame:
                if (self.frame["seat"] != index + 1 or self.seats[index].bot or self.reply is not None
                        or type(data.get("id")) is not int or data["id"] != self.frame["id"]
                        or type(data.get("game")) is not int or data["game"] != self.game):
                    raise Refused("不在你的行动阶段，或画面已更新")
                self.reply = validate(self.frame, data.get("pick"))
            else:
                raise Refused("当前无法执行此操作")
            self._touch()
            return {"ok": True}

    def _snapshot(self, index, since):
        host = index == 0
        seats = [s.public() for s in self.seats]
        if self.status == "playing":
            for seat, player in zip(seats, self.frame.get("party", [])):
                if not seat["claimed"]:
                    seat.update(hp=player["hp"], maxHp=player["maxHp"])
        view = f"{self.revision}/{index}/" + "".join("1" if s["online"] else "0" for s in seats)
        if since == view:
            return {"unchanged": True}
        return {"status": self.status, "seed": self.seed, "game": self.game, "revision": self.revision,
                "view": view, "seats": seats, "heroes": HEROES, "host": host,
                "version": self.settings.get("game"), "build": self.build,
                "styles": self.style_names if self.status=="lobby" else {},
                "me": index + 1 if index is not None and self.seats[index].token else None,
                "invite": self.invite if host else None,
                "resume": len(self.checkpoint.moves) if self.checkpoint else None,
                "frame": self.frame if index is not None else None, "pending": self.reply is not None,
                "profile": self.profile if index is not None else None,
                "history": list(self.history) if index is not None else [],
                "aiError": self.ai_error if host else "", "error": self.error if host else ""}

    def _wake(self, _future):
        with self.cv:
            self.cv.notify_all()

    def _wait_for_action(self, seat, frame, observation, agents, pool):
        """Hold cv only for ownership and submission. Thinking can be preempted."""
        while self.reply is None and not self.stopping:
            if not seat.bot:
                self.cv.wait()
                continue
            generation = seat.generation

            def stale():
                return (self.stopping or self.reply is not None or not seat.bot
                        or generation != seat.generation)

            if self.cv.wait_for(stale, self.ai_delay):
                continue
            pending = pool.submit(agents.decide, observation, seat.strategy)
            pending.add_done_callback(self._wake)
            self.cv.wait_for(lambda: stale() or pending.done())
            if stale():
                # A human taking this seat can play even if the worker is still
                # searching. Re-enabling AI never makes its old result valid.
                pending.cancel()
                continue
            try:
                decision = pending.result()
                self.reply = validate(frame, decision.picks)
                return {"strategy": seat.strategy, "simulations": decision.simulations}
            except (RuntimeError, OSError, ValueError) as error:
                self.reply = validate(frame, choose(observation.frame))
                self.ai_error = str(error)[:160]
                return {"strategy": "heuristic", "fallback": True}
        return {}

    def _play(self, engine, agents, pool):
        saved = self.checkpoint
        if saved:
            saved.replay(engine, lambda: self.stopping)
            with self.cv:
                if self.stopping:
                    return
                self.moves = list(saved.moves)
        for step in range(len(self.moves), self.max_steps + 1):
            frame = engine.read()
            observation = agents.observe(frame) if frame["kind"] != "done" else None
            profile = agents.describe(observation) if observation else None
            with self.cv:
                if self.stopping:
                    return
                if self.checkpoint:
                    if frame["kind"] == "done" or stamp(frame) != self.checkpoint.current:
                        raise Refused("恢复的局面与保存时不同，已停止恢复")
                    self.checkpoint = None
                if frame["kind"] == "done":
                    return frame
                if step == self.max_steps:
                    raise RuntimeError("已达到本局步数上限")
                self.frame, self.reply = frame, None
                self.profile = profile
                self.status = "playing"
                seat = self.seats[frame["seat"] - 1]
                if seat.stop_at_reward and frame["kind"]=="reward":
                    seat.bot = seat.stop_at_reward = False
                    seat.generation += 1
                self._touch()
                report = self._wait_for_action(seat, frame, observation, agents, pool)
                if self.stopping:
                    return
                picks = self.reply
                self.moves.append((stamp(frame), tuple(picks)))
                actions = [frame["choices"][i] for i in picks]
                targets = [f" → #{a['target'] + 1}" if "target" in a else
                           f" → P{a['ally']}" if "ally" in a else
                           (" · 单格" if a["key"] == "Small" else " · 范围") if a["op"] == "reveal" else ""
                           for a in actions]
                self.history.append({"seat": frame["seat"], "name": seat.name, "id": frame["id"],
                                     "actions": [a["name"] for a in actions], "targets": targets,
                                     **report})
                self._touch()
            engine.answer(frame, picks)

    def _run(self):
        end_frame, error = None, None
        try:
            with self.factory(self.seed, ",".join(s.hero for s in self.seats)) as engine:
                with self.cv:
                    if self.stopping:
                        return
                    self.engine = engine
                with self.agents() as agents, ThreadPoolExecutor(1, "SpirePilot AI") as pool:
                    end_frame = self._play(engine, agents, pool)
        except Exception as exc:
            error = str(exc)[:300] or type(exc).__name__
        finally:
            # Expose restart only after the old child and its pipe readers have exited.
            with self.cv:
                self.engine = self.reply = None
                if not self.stopping:
                    if error:
                        self.status, self.error = "error", error
                    else:
                        self.status, self.frame = "done", end_frame
                    self._touch()

    def close(self):
        with self.cv:
            self.stopping = True
            if self.engine:
                self.engine.cancel()
            self.cv.notify_all()
        if self.thread:
            self.thread.join(timeout=5)
