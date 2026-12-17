"""Measure the first few card rewards and follow each run to its real ending."""

from collections import defaultdict
from statistics import mean


class Opening:
    """Observe after each reward. Never credit hypothetical deck changes."""

    def __init__(self, model, hero, limit):
        self.model = model
        self.group = model.styles[hero]
        self.limit = limit
        self.start = None
        self.events = []
        self.offered = set()
        self.chosen = set()
        self.paired = set()
        self.majority = set()

    @property
    def pending(self):
        return bool(self.events and "after" not in self.events[-1])

    def observe(self, observation):
        if self.start is not None and not self.pending:
            return
        experts = self.model.describe(observation)["experts"]
        weights = [round(e["weight"] * 100, 1) for e in experts]
        if self.start is None:
            self.start = weights
        if self.pending:
            self.events[-1]["after"] = weights
            self.paired.update(e["id"] for e in experts[1:] if e["sources"] and e["payoffs"])
            self.majority.update(e["id"] for e in experts[1:] if e["weight"] > 0.5)

    def draft(self, observation, picks):
        f = observation.frame
        if f["kind"] != "reward" or len(self.events) >= self.limit:
            return
        selected = f["choices"][picks[0]] if picks else {}
        for i, action in enumerate(f["choices"]):
            if action.get("op") != "take":
                continue
            for style in self.group[1:]:
                key = action.get("key")
                if (
                    key in style.sources
                    or key in style.payoffs
                    or style.colorless
                    and action.get("colorless")
                ):
                    self.offered.add(style.id)
                    if i in picks:
                        self.chosen.add(style.id)
        self.events.append(
            dict(floor=f["floor"], card=selected.get("key") or ("其他奖励" if picks else "跳过"))
        )

    def result(self, row):
        if self.start is None or self.pending:
            raise ValueError("缺少开局或选牌后的实际观察")
        return dict(
            hero=row["hero"],
            seed=row["seed"],
            strategy=row["strategy"],
            floor=row["floor"],
            result=row["result"],
            experts=[e.label for e in self.group],
            start=self.start,
            rewards=list(self.events),
            offered=sorted(self.offered),
            chosen=sorted(self.chosen),
            paired=sorted(self.paired),
            majority=sorted(self.majority),
        )


def summarize(stories, styles):
    """Count runs, not occurrences. Different builds may overlap in one run."""
    groups = defaultdict(list)
    for story in stories:
        groups[story["strategy"]].append(story)
    if not groups:
        raise ValueError("没有开局样本")
    summary = []
    expected = None
    for key, runs in groups.items():
        seeds = {x["seed"] for x in runs}
        if len(seeds) != len(runs) or (expected is not None and seeds != expected):
            raise ValueError("不同模型必须使用相同且不重复的种子")
        if any(x["result"] not in ("win", "loss") or x["hero"] != styles[key][0].hero for x in runs):
            raise ValueError("存在未完成的对局或其他职业")
        expected = seeds
        totals = []
        for style in styles[key][1:]:
            counts = {
                field: sum(style.id in r[field] for r in runs)
                for field in ("offered", "chosen", "paired", "majority")
            }
            totals.append(dict(id=style.id, label=style.label, **counts))
        summary.append(
            dict(
                strategy=key,
                runs=len(runs),
                floor=round(mean(r["floor"] for r in runs), 2),
                wins=sum(r["result"] == "win" for r in runs),
                styles=totals,
            )
        )
    return summary
