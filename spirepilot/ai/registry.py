"""Validated data-only expert registry. Checkpoints address experts by ID, never position."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

HEROES = ("Ironclad", "Silent", "Defect", "Regent", "Necrobinder", "Fool")


@dataclass(frozen=True)
class Style:
    id: str
    label: str
    sources: frozenset[str] = frozenset()
    payoffs: frozenset[str] = frozenset()
    relics: frozenset[str] = frozenset()
    colorless: bool = False

    @property
    def hero(self):
        return self.id.split(".")[0]

    @property
    def generalist(self):
        return self.id.endswith(".open")

    def export(self):
        return dict(
            id=self.id,
            label=self.label,
            sources=sorted(self.sources),
            payoffs=sorted(self.payoffs),
            relics=sorted(self.relics),
            colorless=self.colorless,
        )


def registry(rows, base=None):
    if not isinstance(rows, list) or not rows:
        raise ValueError("专家清单应为非空 JSON 数组")
    table = {h: list(base[h]) if base else [Style(h + ".open", "均衡过渡")] for h in HEROES}
    for obj in rows:
        if not isinstance(obj, dict) or set(obj) - set(Style.__dataclass_fields__):
            raise ValueError("专家配置字段无效")
        name, label = obj.get("id", ""), obj.get("label", "")
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z]+[.][a-z][a-z_0-9]{0,39}", name)
            or name.split(".")[0] not in HEROES
            or not isinstance(label, str)
            or not label.strip()
            or len(label) > 24
            or not label.isprintable()
            or type(obj.get("colorless", False)) is not bool
        ):
            raise ValueError("专家编号、名称或无色标志无效")

        def names(key, obj=obj, name=name):
            values = obj.get(key, [])
            if (
                not isinstance(values, list)
                or len(values) > 128
                or not all(isinstance(v, str) and re.fullmatch("[A-Z0-9_]{1,80}", v) for v in values)
            ):
                raise ValueError(f"{name} 的 {key} 应为卡牌或遗物编号列表")
            return frozenset(values)

        style = Style(
            name, label, names("sources"), names("payoffs"), names("relics"), obj.get("colorless", False)
        )
        if not (style.sources or style.payoffs or style.relics or style.colorless):
            raise ValueError(f"缺少流派证据 {name}")
        group = table[style.hero]
        if len(group) >= 32 or any(s.id == name or s.label == label for s in group):
            raise ValueError(f"专家重复或达到数量上限 {name}")
        group.append(style)
    if any(len(group) < 2 for group in table.values()):
        raise ValueError("每个职业至少需要一个专属流派")
    return {h: tuple(v) for h, v in table.items()}


def load_styles(file, base=None):
    path = Path(file)
    if path.stat().st_size > 500_000:
        raise ValueError("专家配置过大")
    return registry(json.loads(path.read_text(encoding="utf8")), base)


STYLES = load_styles(Path(__file__).with_name("styles.json"))
