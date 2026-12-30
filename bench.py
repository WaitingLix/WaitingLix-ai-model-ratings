#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""bench.py — 评测口径的唯一定义处

设计约束：
  * 每个 AA 评测来源对应一条 Source 声明；Slot 绑定来源、字段与标度，
    同一来源的多个指标共用一份版本与任务数。
  * ``field`` 是来源接口条目里的字段路径，点号分隔（如 ``judged.scores.literate``）：
    每个来源一个接口，条目里的 ``score`` 就是该评测的原始分，少数评测有更细的子字段。
  * 版本、任务数与字段的核对在 aa.py（AA 适配层）；Source 各字段的含义见 aa.Source。

对外接口：
    SOURCES      当前启用的评测来源
    SOURCE_BY_KEY  来源 key -> Source
    SLOTS        当前启用的六个计分槽位，顺序即表格列序
    LANG         派生列（√(Literate × Scannable)）
    active()     槽位 -> 来源声明
    slot_of()    槽位 -> 槽位声明
    active_sources()  当前启用的来源，按声明顺序
    task_counts()  来源 key -> 任务数
    validate()   检查口径配置是否自洽
    check_weights()  权重键与评分因子是否一致
"""
from __future__ import annotations

from dataclasses import dataclass

import aa


class ConfigError(RuntimeError):
    """口径配置自相矛盾（来源缺失、槽位引用错误、权重键不符等）。"""


@dataclass(frozen=True)
class Slot:
    """表格的一列。

    key      数据键、config.json 的权重键，也是表格列头。
    label    页面与告警里展示的完整名称。
    source   对应 bench.SOURCES 的 key；派生列为空。
    field    来源接口条目里的字段路径，点号分隔（如 judged.scores.literate）。
    scale    原始值到 0–100 的归一化方式：fraction 把 0–1 的通过率乘 100，
             elo_div20 在给定 Elo 参照时按 bench.win_prob 折算为对参照模型的胜率。
    derived  为真时表示派生列，由其他列算出。
    """

    key: str
    label: str
    source: str = ""
    field: str = ""
    scale: str = ""
    derived: bool = False


# 评测来源。顺序即页脚列出来源的顺序；字段语义与版本锁定规则见 aa.Source。
SOURCES: tuple[aa.Source, ...] = (
    aa.Source("frontiercode", "FrontierCode-AA", "frontiercode-2-0", tasks=132),
    aa.Source("terminalbench", "Terminal-Bench", "terminalbench-4-1", tasks=66),
    aa.Source("automationbench", "AutomationBench-AA", "automationbench-aa", version="1.5", tasks=100),
    aa.Source("briefcase", "AA-Briefcase", "aa-briefcase", version="1.1", tasks=91),
    aa.Source("personalitybench", "AA-PersonalityBench", "aa-personalitybench"),
)
SOURCE_BY_KEY: dict[str, aa.Source] = {s.key: s for s in SOURCES}

# 槽位顺序即表格列序；改这里等于改页面版式，必须同步确认导出结果。
SLOTS: tuple[Slot, ...] = (
    Slot("FC", "FrontierCode", "frontiercode", "score", "fraction"),
    Slot("TB", "Terminal-Bench", "terminalbench", "score", "fraction"),
    Slot("Auto", "AutomationBench", "automationbench", "score", "fraction"),
    Slot("Brief", "Briefcase", "briefcase", "score", "elo_div20"),
    Slot("Literate", "Literate", "personalitybench", "judged.scores.literate", "elo_div20"),
    Slot("Scannable", "Scannable", "personalitybench", "judged.scores.scannable", "elo_div20"),
)
LANG = Slot("Lang", "Lang", derived=True)
ALL_SLOTS: tuple[Slot, ...] = SLOTS + (LANG,)

# 参与总分合成的评分因子（Literate / Scannable 先合成 Lang）
COMPONENTS: tuple[str, ...] = ("FC", "TB", "Auto", "Brief", "Lang")

# --------------------------------------------------------------------------- #
# 三项数据（每任务成本 / 输出 token / 耗时）的口径
# --------------------------------------------------------------------------- #
# 参与三项的槽位。汇总权重直接取 config.json -> weights 里这几个槽位的值。
USAGE_SLOTS: tuple[str, ...] = ("FC", "TB", "Auto", "Brief")

# 单价只有这个槽位的评测接口条目带；其余槽位的成本按变体 id 去它那里取价。
PRICE_SLOT = "Brief"

# 每个 Elo 维度分别选取参照。依次以每个候选为参照，将各模型的 Elo
# 折算为胜率 p（0 到 1），再对这些胜率计算 4p(1 − p) 的平均值。
# 均值越高，这些模型的胜率对 Elo 差异越敏感。运行时按 slug 读取参照的 Elo。
ELO_REFS: dict[str, str] = {
    "Brief": "gpt-6-2-sol",
    "Literate": "tencent-hy4",
    "Scannable": "glm-5-4",
}

# Elo 的定义单位：400 分差 = 10:1 胜算
ELO_SCALE = 400.0


def win_prob(elo: float, ref_elo: float) -> float:
    """相对参照模型的胜率，0–100。"""
    return 100.0 / (1.0 + 10.0 ** ((ref_elo - elo) / ELO_SCALE))


# 源模型在清单中时，沿用其各维度分数，覆盖指定维度后另算一条虚拟对照。
VIRTUAL_TWINS: dict[str, dict] = {
    "GPT-6.2 Sol": {
        "suffix": " 说人话版",
        "dims": {"Literate": 50.0, "Scannable": 50.0},
    },
}


def slot_of(slot_key: str) -> Slot:
    """按 key 找槽位声明。找不到就报错。"""
    slot = next((s for s in ALL_SLOTS if s.key == slot_key), None)
    if slot is None:
        raise ConfigError(f"未知槽位：{slot_key}")
    return slot


def active(slot_key: str) -> aa.Source:
    """槽位当前指向的来源声明。找不到就报错。"""
    slot = slot_of(slot_key)
    if slot.derived or not slot.source:
        raise ConfigError(f"槽位 {slot_key} 没有对应的评测来源")
    src = SOURCE_BY_KEY.get(slot.source)
    if src is None:
        raise ConfigError(f"槽位 {slot_key} 指向的来源不存在：{slot.source}")
    return src


def active_sources() -> tuple[aa.Source, ...]:
    """当前被槽位用到的来源，按声明顺序。"""
    used = {s.source for s in SLOTS if s.source}
    return tuple(s for s in SOURCES if s.key in used)


def task_counts() -> dict[str, int]:
    """返回记录了任务数的来源 key -> 任务数。"""
    return {s.key: s.tasks for s in active_sources() if s.tasks is not None}


def validate() -> None:
    """检查口径配置是否自洽，所有问题一次列出。"""
    problems: list[str] = []

    keys: set[str] = set()
    apis: set[str] = set()
    for s in SOURCES:
        if not s.key:
            problems.append("来源缺少 key")
            continue
        if s.key in keys:
            problems.append(f"来源 key 重复：{s.key}")
        keys.add(s.key)
        if not s.name:
            problems.append(f"来源 {s.key}：未指定来源名")
        if not s.api:
            problems.append(f"来源 {s.key}：未指定评测接口 slug")
        if s.api in apis:
            problems.append(f"来源 {s.key}：评测接口 {s.api} 被多条来源声明共用")
        apis.add(s.api)
        if s.version is not None and not isinstance(s.version, str):
            problems.append(f"来源 {s.key}：version 应为字符串或留空，当前 {s.version!r}")
        if s.tasks is not None and (
            not isinstance(s.tasks, int) or isinstance(s.tasks, bool) or s.tasks <= 0
        ):
            problems.append(f"来源 {s.key}：tasks 应为正整数或留空，当前 {s.tasks!r}")

    measured: dict[tuple[str, str], str] = {}
    used: set[str] = set()
    slot_keys: set[str] = set()
    for slot in ALL_SLOTS:
        if not slot.key or slot.key in slot_keys:
            problems.append(f"槽位 key 缺失或重复：{slot.key!r}")
        slot_keys.add(slot.key)
        if slot.derived:
            continue
        src = SOURCE_BY_KEY.get(slot.source)
        if src is None:
            problems.append(f"槽位 {slot.key} 指向的来源不存在：{slot.source}")
        else:
            used.add(slot.source)
        if not slot.field:
            problems.append(f"槽位 {slot.key}：未指定字段")
        if slot.scale not in ("fraction", "elo_div20"):
            problems.append(f"槽位 {slot.key}：未知的归一化方式 {slot.scale}")
        combo = (slot.source, slot.field)
        if combo in measured:
            problems.append(
                f"槽位 {slot.key} 与 {measured[combo]} 读取同一来源的同一字段"
                f"（{slot.source} / {slot.field}）"
            )
        measured[combo] = slot.key

    for s in SOURCES:
        if s.key and s.key not in used:
            problems.append(f"来源 {s.key} 未被任何槽位引用")

    for name in COMPONENTS:
        if name not in slot_keys:
            problems.append(f"评分因子 {name} 没有对应槽位")

    for key in ELO_REFS:
        slot = next((s for s in SLOTS if s.key == key), None)
        if slot is None:
            problems.append(f"ELO_REFS 的键 {key} 不是槽位")
        elif slot.scale != "elo_div20":
            problems.append(f"ELO_REFS 的键 {key} 指向的槽位不是 Elo 标度")

    # 三项数据：槽位要存在、任务数要已记录（否则无法按任务换算）
    for key in USAGE_SLOTS:
        slot = next((s for s in SLOTS if s.key == key), None)
        if slot is None:
            problems.append(f"USAGE_SLOTS 的键 {key} 不是槽位")
            continue
        src = SOURCE_BY_KEY.get(slot.source)
        if src is not None and src.tasks is None:
            problems.append(
                f"USAGE_SLOTS 的 {key} 指向的来源 {src.key} 未记录任务数，无法按任务换算"
            )
    if PRICE_SLOT not in USAGE_SLOTS:
        problems.append(f"PRICE_SLOT {PRICE_SLOT} 不在 USAGE_SLOTS 里")

    if problems:
        raise ConfigError("bench.py 口径配置有误：\n" + "\n".join(f"  {p}" for p in problems))


def check_weights(weights: dict) -> str | None:
    """权重键必须与评分因子完全对应，否则返回问题描述。"""
    expected = set(COMPONENTS)
    got = set(weights)
    if got == expected:
        return None
    missing = sorted(expected - got)
    extra = sorted(got - expected)
    parts = []
    if missing:
        parts.append("缺少 " + "/".join(missing))
    if extra:
        parts.append("多出 " + "/".join(extra))
    return "权重键与评分因子不一致：" + "；".join(parts)
