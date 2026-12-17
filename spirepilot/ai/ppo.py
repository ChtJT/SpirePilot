"""On-policy PPO with GAE, an explicit action mask, and Adam. Standard library only."""

import math
from dataclasses import dataclass

from .features import Encoded
from .model import GATE, Model, dot, vector


@dataclass(frozen=True)
class Step:
    observation: Encoded
    action: int
    logp: float
    value: float
    reward: float


@dataclass(frozen=True)
class Sample:
    step: Step
    advantage: float
    target: float


def returns(episode, bootstrap=0.0, gamma=0.992, lam=0.95):
    """Call once per trajectory. Non-terminal horizons bootstrap from the last observation."""
    result = []
    advantage = 0.0
    value = bootstrap
    for step in reversed(episode):
        delta = step.reward + gamma * value - step.value
        advantage = delta + gamma * lam * advantage
        result.append(Sample(step, advantage, advantage + step.value))
        value = step.value
    return result[::-1]


def clipped_ratio(ratio, advantage, clip):
    """Derivative of the clipped surrogate with respect to the new log probability."""
    if (advantage > 0 and ratio > 1 + clip) or (advantage < 0 and ratio < 1 - clip):
        return 0.0
    return ratio * advantage


def _add(target, row, coeff, start=0):
    for k, x in enumerate(row, start):
        target[k] += coeff * x


def policy_gradient(obs, output, action, coeff, entropy_bonus, grad):
    """Differentiate the actual marginal probability, including its mixture weights."""
    probs, gate, policies, slopes = output
    logs = [math.log(max(p, 1e-30)) for p in probs]
    entropy = -dot(logs, probs)
    upstream = [-entropy_bonus * (1 + x) for x in logs]
    upstream[action] += coeff / max(1e-30, probs[action])
    marginal = dot(upstream, probs)
    shared = [0.0] * len(probs)
    for e, mix, conditional, slope in zip(obs.experts, gate, policies, slopes):
        head = grad.get(e.id)
        center = dot(upstream, conditional)
        if head is not None:
            _add(head, e.gate, mix * (center - marginal) * slope)
        for j, (p, row) in enumerate(zip(conditional, e.features)):
            da = mix * p * (upstream[j] - center)
            if head is not None:
                _add(head, row, da, len(GATE))
            shared[j] += da
    if "actor" in grad:
        for row, derivative in zip(obs.features, shared):
            _add(grad["actor"], row, derivative)
    if obs.campaign and obs.career in grad:
        for row, derivative in zip(obs.campaign, shared):
            _add(grad[obs.career], row, derivative)
    for key, value in zip(obs.preferences, shared):
        if key in grad:
            grad[key][0] += value
    return entropy


class Trainer:
    def __init__(
        self,
        model=None,
        optimizer=None,
        *,
        lr=0.006,
        clip=0.2,
        entropy=0.008,
        kl_limit=0.025,
        only=None,
        campaign=False,
        preferences=False,
        practice=None,
    ):
        self.model = model or Model()
        self.lr, self.clip, self.entropy, self.kl_limit = lr, clip, entropy, kl_limit
        if only and (only not in self.model.params or "." not in only):
            raise ValueError(f"未注册的流派专家 {only}")
        self.only = only
        self.campaign = campaign
        if preferences and (not campaign or only):
            raise ValueError("卡牌偏好需在单人长期策略上单独训练")
        self.preferences = preferences
        if practice and (
            only
            or preferences
            or not campaign
            or not any(
                s.id == practice and not s.generalist for group in self.model.styles.values() for s in group
            )
        ):
            raise ValueError("--practice 只能单独指定一个已注册的专属专家")
        self.practice = practice
        self.m, self.v, self.count = {}, {}, {}
        for k, values in self.model.params.items():
            self.m[k], self.v[k], self.count[k] = [0.0] * len(values), [0.0] * len(values), 0
        self.updates = 0
        if optimizer is not None:
            if (
                not isinstance(optimizer, dict)
                or type(optimizer.get("updates")) is not int
                or not 0 <= optimizer["updates"] <= 10**10
                or any(
                    not isinstance(optimizer.get(k), dict) or optimizer[k].keys() != self.count.keys()
                    for k in ("m", "v", "count")
                )
            ):
                raise ValueError("优化器与模型不匹配")
            self.updates = optimizer["updates"]
            for k, values in self.model.params.items():
                self.count[k] = optimizer["count"][k]
                self.m[k] = list(vector(optimizer["m"][k], len(values)))
                self.v[k] = list(vector(optimizer["v"][k], len(values)))
                if (
                    min(self.v[k]) < 0
                    or type(self.count[k]) is not int
                    or not 0 <= self.count[k] <= self.updates
                ):
                    raise ValueError("优化器计数或方差无效")

    def state(self):
        return {"updates": self.updates, "count": self.count, "m": self.m, "v": self.v}

    def _adam(self, grad):
        scale = 1 / max(1.0, math.sqrt(sum(g * g for row in grad.values() for g in row)) / 0.5)
        params = self.model.params.copy()
        for k, row in grad.items():
            if not any(row):
                continue
            if k not in self.m:
                self.m[k], self.v[k], self.count[k] = [0.0], [0.0], 0
                params[k] = (0.0,)
            self.count[k] += 1
            first, second = 1 - 0.9 ** self.count[k], 1 - 0.999 ** self.count[k]
            updated = []
            m, v = self.m[k], self.v[k]
            for j, (x, g) in enumerate(zip(params[k], row)):
                g *= scale
                m[j] = 0.9 * m[j] + 0.1 * g
                v[j] = 0.999 * v[j] + 0.001 * g * g
                update = (m[j] / first) / (math.sqrt(v[j] / second) + 1e-8)
                value = x + self.lr * update
                # Avoid letting one lucky offer overwhelm deck evidence.
                updated.append(max(-2.5, min(2.5, value)) if k.startswith("pick/") else value)
            params[k] = tuple(updated)
        self.updates += 1
        self.model = Model(self.model.styles, params)

    def _gradients(self, slab):
        if self.practice:
            grad = {self.practice: [0.0] * len(self.model.params[self.practice])}
            for sample in slab:
                obs = sample.step.observation
                for i in obs.style_offers(self.practice):
                    grad[obs.preferences[i]] = [0.0]
            return grad
        if self.preferences:
            # Grow the sparse table only for options actually encountered in
            # this minibatch. Missing keys have zero score (and zero Adam state).
            grad = {"run/value": [0.0] * len(self.model.params["run/value"])}
            for sample in slab:
                for key in sample.step.observation.preferences:
                    if not key or key in grad:
                        continue
                    grad[key] = [0.0]
            return grad
        return {
            k: [0.0] * len(v)
            for k, v in self.model.params.items()
            if (
                k == self.only
                if self.only
                else not k.startswith("pick/") and k.startswith("run/") == self.campaign
            )
        }

    def update(self, samples, rng, epochs=3, batch=192):
        if not samples or epochs < 1 or batch < 1:
            raise ValueError("PPO 需要非空样本、正数轮次和批量")
        active = [s.advantage for s in samples if len(s.step.observation.choices) > 1]
        mean = sum(active) / max(1, len(active))
        std = math.sqrt(sum((a - mean) ** 2 for a in active) / max(1, len(active)) + 1e-8)
        if len(active) < 2 or std < 1e-3:
            mean, std = 0.0, 1.0
        order = list(samples)
        updates = 0
        totals = [0.0, 0.0, 0.0, 0.0]
        for _ in range(epochs):
            rng.shuffle(order)
            for start in range(0, len(order), batch):
                slab = order[start : start + batch]
                grad = self._gradients(slab)
                n, kl, clipped, entropy, value_error = 0, 0.0, 0, 0.0, 0.0
                for sample in slab:
                    step = sample.step
                    obs = step.observation
                    residual = sample.target - self.model.value(obs, self.campaign)
                    value_error += residual**2
                    value_key = "run/value" if self.campaign else "critic"
                    if value_key in grad:
                        _add(grad[value_key], obs.state, 0.5 * residual / len(slab))
                    if len(obs.choices) == 1:
                        continue
                    n += 1
                    output = self.model.forward(obs)
                    diff = math.log(max(output[0][step.action], 1e-30)) - step.logp
                    ratio = math.exp(diff)
                    kl += ratio - 1 - diff
                    clipped += abs(ratio - 1) > self.clip
                    coeff = clipped_ratio(ratio, (sample.advantage - mean) / std, self.clip)
                    entropy += policy_gradient(obs, output, step.action, coeff, self.entropy, grad)
                n = max(1, n)
                if kl / n > self.kl_limit:
                    break
                for k, row in grad.items():
                    if k not in ("critic", "run/value"):
                        grad[k] = [g / n for g in row]
                self._adam(grad)
                updates += 1
                for i, value in enumerate((kl / n, clipped / n, entropy / n, value_error / len(slab))):
                    totals[i] += value
            else:
                continue
            break
        stats = dict(
            zip(
                ("kl", "clip_fraction", "entropy", "value_mse"),
                (round(x / max(1, updates), 6) for x in totals),
            )
        )
        return dict(stats, updates=updates, steps=len(samples), decisions=len(active))
