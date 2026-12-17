"""Engine-independent decision API for single-player, co-op and external bridges."""

from collections import defaultdict
from dataclasses import replace

from ..policy import choose
from . import DEFAULT_SIMS, STRATEGIES, Decision
from .model import Model
from .observation import Memory
from .search import problem


class Squad:
    def __init__(self, model=None, worker=None, simulations=DEFAULT_SIMS):
        if type(simulations) is not int or not 1 <= simulations <= 65536:
            raise ValueError("搜索次数应在 1 到 65536 之间")
        self.memory = defaultdict(Memory)
        self.model = model or Model()
        self.prior = Model(self.model.styles)
        self.simulations = simulations
        self.worker_factory = worker
        self.worker = None

    def observe(self, frame):
        return self.memory[frame["seat"]].observe(frame)

    def describe(self, observation):
        profile = self.model.describe(observation)
        if observation.frame["kind"] == "reward":
            encoded = self.model.encode(observation)
            probs, gate, policies, _ = self.model.forward(encoded)
            winner = max(range(len(probs)), key=probs.__getitem__)
            picks = encoded.picks(winner)
            source = max(range(len(gate)), key=lambda i: gate[i] * policies[i][winner])
            profile["draft"] = dict(
                pick=picks,
                name=observation.frame["choices"][picks[0]]["name"] if picks else "跳过",
                expert=encoded.experts[source].label,
                policy=round(probs[winner], 5),
                options=self._offers(observation, profile, encoded, probs),
            )
        return profile

    def _offers(self, observation, profile, encoded, probs):
        """Project deck evidence only, without advancing the environment or memory."""
        frame = observation.frame
        owner = frame["player"]
        suggestions = []
        for index, prob in enumerate(probs):
            picks = encoded.picks(index)
            card = frame["choices"][picks[0]] if len(picks) == 1 else None
            row = dict(index=picks[0] if picks else None, policy=round(prob, 5))
            suggestions.append(row)
            if not card or card.get("op") != "take" or not card.get("key"):
                continue
            deck = dict(
                owner, deck=[*owner["deck"], card["name"]], deckIds=[*owner["deckIds"], card["key"]]
            )
            if card.get("colorless"):
                deck["colorlessIds"] = [*owner["colorlessIds"], card["key"]]
            future = self.model.describe(replace(observation, frame=dict(frame, player=deck)))
            pairs = zip(profile["experts"][1:], future["experts"][1:])
            old, new = max(pairs, key=lambda pair: pair[1]["weight"] - pair[0]["weight"])
            if new["weight"] - old["weight"] >= 0.005:
                row.update(expert=new["label"], before=old["weight"], after=new["weight"])
        return suggestions

    def decide(self, observation, strategy):
        """No mutation of belief history. A preempted decision is safe to drop."""
        f = observation.frame
        if strategy not in STRATEGIES:
            raise ValueError("未知策略")
        if strategy == "heuristic":
            return Decision(choose(f))
        model = self.prior if strategy == "mcts" else self.model
        encoded = model.encode(observation)
        if len(encoded.choices) == 1:
            return Decision(encoded.picks(0))
        probs = model.policy(encoded)
        if (
            strategy in ("mcts", "hybrid")
            and f["kind"] == "battle"
            and f["min"] == f["max"] == 1
            and f["detail"]["enemies"]
        ):
            job = problem(observation, probs, self.simulations, model.styles)
            if self.worker_factory is None:
                raise RuntimeError("未配置搜索进程")
            if self.worker is None:
                self.worker = self.worker_factory()
            try:
                return self.worker.run(job)
            except (ValueError, RuntimeError, OSError):
                self.close()
                raise
        return Decision(encoded.picks(max(range(len(probs)), key=probs.__getitem__)))

    def close(self):
        if self.worker:
            self.worker.close()
            self.worker = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
