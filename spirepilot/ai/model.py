"""A soft mixture of independent per-build policies, a router and a shared critic."""

import hashlib
import json
import math
import operator
import os
import tempfile
from pathlib import Path

from .features import ACTIONS, PREFERENCE, STATE, encode, softmax
from .registry import HEROES, STYLES, load_styles, registry
from .styles import Profile

VERSION = "spirepilot-moe-ppo-2"
CAMPAIGN = (
    "rule",
    "skip",
    "late_skip",
    "large_skip",
    "attack",
    "skill",
    "power",
    "attack_fraction",
    "early_attack",
    "defense",
    "first_power",
    "damage",
    "block",
    "draw",
    "cost",
    "scaling",
    "premium",
    "copies",
    "fit",
    "matches",
    "smith_scaling",
    "smith_attack",
    "heal",
    "heal_missing",
    "late_heal",
    "smith",
    "shop_card",
    "shop_relic",
    "remove",
    "leave",
    "monster",
    "elite",
    "unknown",
    "shop",
    "rest",
    "rest_missing",
    "rule_event",
    "rule_route",
    "rule_draft",
)
GATE = ("bias", "progress", "sources", "payoffs", "paired", "relic", "hp", "size", "floor")
HEAD = (
    "source",
    "payoff",
    "ready",
    "complement",
    "fit",
    "rule",
    "skip",
    "draft",
    "upgrade",
    "finisher",
    "damage",
    "block",
    "draw",
    "power",
    "end",
    "potion",
    "cost",
    "heal",
    "elite",
)
FEATURES = hashlib.sha256(repr((STATE, ACTIONS, GATE, HEAD, CAMPAIGN)).encode()).hexdigest()
DEFAULT_MODEL = Path(__file__).with_name("weights.json")

try:
    from math import sumprod as dot
except ImportError:  # Python 3.10–3.11

    def dot(a, b):
        if len(a) != len(b):
            raise ValueError("特征维度不匹配")
        return sum(map(operator.mul, a, b))


def vector(values, size):
    if (
        not isinstance(values, list)
        or len(values) != size
        or not all(type(v) in (int, float) and abs(v) <= 1e12 and math.isfinite(v) for v in values)
    ):
        raise ValueError("模型参数长度或数值无效")
    return tuple(map(float, values))


class Model:
    def __init__(self, styles=STYLES, params=None):
        self.styles = styles
        self.params = {"actor": (0.0,) * len(ACTIONS), "critic": (0.0,) * len(STATE)}
        self.params.update({"run/" + h: (0.0,) * len(CAMPAIGN) for h in HEROES})
        self.params["run/value"] = (0.0,) * len(STATE)
        for group in styles.values():
            for style in group:
                self.params[style.id] = (0.0,) * (len(GATE) + len(HEAD))
        if params:
            self.params.update(params)

    def extend(self, file):
        """Add IDs without renumbering or replacing any existing weights."""
        return Model(load_styles(file, self.styles), self.params)

    def encode(self, observation):
        return encode(observation, self.styles)

    def fingerprint(self):
        """Independent of optimizer state, filenames and run metadata."""
        styles = [s.export() for hero in HEROES for s in self.styles[hero] if not s.generalist]
        payload = json.dumps([FEATURES, styles, self.params], sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()

    def _route(self, rows):
        logits, slopes = [], []
        for name, prior, inputs in rows:
            # A bounded learned adjustment cannot override all deck evidence.
            # Before any acquisitions, every new run starts with the same gate.
            response = math.tanh(dot(self.params[name][: len(GATE)], inputs))
            scale = 1.2 * inputs[1]
            logits.append(prior + scale * response)
            slopes.append(scale * (1 - response**2))
        return softmax(logits), slopes

    def forward(self, encoded):
        gate, slopes = self._route((e.id, e.logit, e.gate) for e in encoded.experts)
        shared = [b + dot(self.params["actor"], row) for b, row in zip(encoded.bias, encoded.features)]
        if encoded.campaign:
            theta = self.params[encoded.career]
            shared = [value + dot(theta, row) for value, row in zip(shared, encoded.campaign)]
        # An unseen reward or a checkpoint trained before item-level learning
        # has zero adjustment. The build experts still handle it normally.
        for i, key in enumerate(encoded.preferences):
            if key in self.params:
                shared[i] += self.params[key][0]
        policies = []
        for e in encoded.experts:
            theta = self.params[e.id][len(GATE) :]
            policies.append(
                softmax([x + b + dot(theta, row) for x, b, row in zip(shared, e.bias, e.features)])
            )
        probabilities = tuple(dot(gate, terms) for terms in zip(*policies))
        return probabilities, gate, policies, slopes

    def policy(self, encoded):
        return self.forward(encoded)[0]

    def value(self, encoded, campaign=False):
        return dot(self.params["run/value" if campaign else "critic"], encoded.state)

    def describe(self, observation):
        p = Profile(observation.frame, self.styles)
        weights, _ = self._route((e.style.id, *p.gate(e)) for e in p.experts)
        experts = [
            dict(
                id=e.style.id,
                label=e.style.label,
                weight=round(w, 5),
                sources=e.sources,
                payoffs=e.payoffs,
                relics=e.relics,
            )
            for e, w in zip(p.experts, weights)
        ]
        return {"hero": p.hero, "experts": experts, "deckSize": p.size}

    def save(self, path, *, metadata=None, optimizer=None):
        """Atomic parameter export. No transitions or game state are persisted."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        styles = [s.export() for hero in HEROES for s in self.styles[hero] if not s.generalist]
        record = {
            "format": VERSION,
            "features": FEATURES,
            "styles": styles,
            "params": self.params,
            "metadata": metadata or {},
            "optimizer": optimizer,
        }
        # Online learning adds sparse keys in encounter order. Sorting makes an
        # uninterrupted run and a resumed run byte-comparable as well.
        payload = (
            json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False, sort_keys=True)
            + "\n"
        )
        if len(payload.encode("utf8")) > 4_000_000:
            raise ValueError("模型文件过大，已保留上次完成的快照")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, mode="w", encoding="utf8", newline="\n", delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(payload)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @classmethod
    def read(cls, path):
        with Path(path).open("rb") as source:
            buf = source.read(4_000_001)
        if len(buf) > 4_000_000:
            raise ValueError("模型文件过大")
        obj = json.loads(buf)
        if (
            not isinstance(obj, dict)
            or obj.get("format") != VERSION
            or obj.get("features") != FEATURES
            or not isinstance(obj.get("metadata"), dict)
            or not isinstance(obj.get("params"), dict)
        ):
            raise ValueError("模型格式或特征版本不匹配")
        model = cls(registry(obj.get("styles")))
        for name in sorted(obj["params"].keys() - model.params.keys()):
            found = PREFERENCE.fullmatch(name)
            if not found or found[1] not in HEROES:
                raise ValueError("未知的偏好参数")
            model.params[name] = (0.0,)
        if model.params.keys() != obj["params"].keys():
            raise ValueError("模型参数与专家清单不一致")
        model.params = {k: vector(obj["params"][k], len(v)) for k, v in model.params.items()}
        return model, obj["metadata"], obj.get("optimizer")

    @classmethod
    def load(cls, path=None):
        return cls.read(path or DEFAULT_MODEL)[0]
