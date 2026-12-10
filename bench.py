#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""bench.py — 评测口径的唯一定义处

设计约束：
  * 一个 benchmark 的原子单位是 (slug, version)，id 写作 ``slug@version``，
    由 ``Bench.id`` 生成，版本变化必然改变 id。``family`` 是显示名。
  * 换 benchmark 时新增一条并把槽位指过去，槽位只声明当前指向哪个条目。
  * 槽位（表格的一列）与具体条目解耦：槽位是页面契约，条目是可替换的内容。
  * ``api`` 是该评测在 AA 评测接口里的 slug，取数走
    ``/api/evaluations/{api}/models``（见 scraper.fetch_eval_models）。
  * ``field`` 是**该评测接口条目里**的字段路径，点号分隔（如 ``judged.scores.literate``）：
    每个评测一个接口，条目里 ``score`` 就是该评测的原始分，少数评测有更细的子字段。
  * ``tasks`` 是该评测版本的任务数，与 (slug, version) 绑定写死。0 表示未记录。
  * 这里只描述事实与配置。告警文本只写"看到了什么"。

对外接口：
    BENCHMARKS   所有已知条目（含暂未启用的）
    SLOTS        当前启用的六个计分槽位，顺序即表格列序
    LANG         派生列（√(Literate × Scannable)），不直接取数
    active()     槽位 -> 条目
    versions()   页头/元数据用的 family -> version 映射
    task_counts()  当前启用条目 id -> 任务数（未记录的条目不在其中）
    fetch_targets()  本次需要拉取数据的条目（启用的 + 可能更新的同族条目）
    audit()      版本巡检，返回事实性提示
    coverage()   某字段在给定对象集合中的命中情况
    USAGE_SLOTS / PRICE_SLOT  三项数据（成本 / 输出 token / 耗时）的口径
"""
from __future__ import annotations

import re
from dataclasses import dataclass


class ConfigError(RuntimeError):
    """口径配置自相矛盾（条目缺失、id 与 family/version 不符、同族多版本并存）。"""


@dataclass(frozen=True)
class Bench:
    """一个具体的评测口径：(slug, version) 的唯一组合，id 由两者拼成。

    api       该评测在 AA 评测接口里的 slug（``/api/evaluations/{api}/models``）
    field     该评测接口条目里的字段路径，点号分隔（如 ``judged.scores.literate``）
    site_fmt  页头写法，{v} 为版本号；空字符串表示不在页头展示
    tasks     该版本的任务数；0 表示未记录
    """

    slug: str
    family: str
    version: str
    api: str
    field: str
    scale: str
    order: int  # 同一 family 内的代际序号，仅用于判断"有没有更新的"
    site_fmt: str = ""
    tasks: int = 0

    @property
    def id(self) -> str:
        return f"{self.slug}@{self.version.lower()}"


# 已知条目。槽位只指向显式选中的条目，其余保留在册备用。
# tasks 与 (slug, version) 绑定：换版本或换 benchmark 时顺手改这一行。
BENCHMARKS: dict[str, Bench] = {
    b.id: b
    for b in (
        Bench("frontiercode", "FrontierCode", "2.0", "frontiercode-2-0", "score", "fraction", 20,
              site_fmt="FrontierCode-AA {v}", tasks=132),
        Bench("frontiercode", "FrontierCode", "1.0", "frontiercode", "score", "fraction", 10,
              site_fmt="FrontierCode-AA {v}"),
        Bench("terminalbench", "Terminal-Bench", "4.1", "terminalbench-4-1", "score", "fraction", 41,
              site_fmt="Terminal-Bench {v}", tasks=66),
        Bench("terminalbench", "Terminal-Bench", "4.0", "terminalbench-4-0", "score", "fraction", 40,
              site_fmt="Terminal-Bench {v}"),
        Bench("automationbench", "AutomationBench", "AA", "automationbench-aa", "score", "fraction", 1,
              tasks=657),
        Bench("briefcase", "Briefcase", "1.1", "aa-briefcase", "score", "elo_div20", 11,
              site_fmt="AA-Briefcase v{v}", tasks=91),
        Bench("personalitybench.literate", "PersonalityBench", "1.0", "aa-personalitybench",
              "judged.scores.literate", "elo_div20", 10),
        Bench("personalitybench.scannable", "PersonalityBench", "1.0", "aa-personalitybench",
              "judged.scores.scannable", "elo_div20", 10),
    )
}


@dataclass(frozen=True)
class Slot:
    """表格的一列。bench 指向当前启用的条目，derived 表示由其他列算出。"""

    key: str
    code: str
    label: str
    bench: str
    derived: bool = False


# 槽位顺序即表格列序；改这里等于改页面版式，必须同步确认导出结果。
SLOTS: tuple[Slot, ...] = (
    Slot("FC", "FC", "FrontierCode", "frontiercode@2.0"),
    Slot("TB", "TB", "Terminal-Bench", "terminalbench@4.1"),
    Slot("Auto", "Auto", "AutomationBench", "automationbench@aa"),
    Slot("Brief", "Brief", "Briefcase", "briefcase@1.1"),
    Slot("Literate", "Literate", "Literate", "personalitybench.literate@1.0"),
    Slot("Scannable", "Scannable", "Scannable", "personalitybench.scannable@1.0"),
)
LANG = Slot("Lang", "Lang", "Lang", "", derived=True)
ALL_SLOTS: tuple[Slot, ...] = SLOTS + (LANG,)

# 参与总分合成的因子（Literate / Scannable 先合成 Lang，不单独加权）
COMPONENTS: tuple[str, ...] = ("FC", "TB", "Auto", "Brief", "Lang")

# --------------------------------------------------------------------------- #
# 三项数据（每任务成本 / 输出 token / 耗时）的口径
# --------------------------------------------------------------------------- #
# 参与三项的槽位。汇总权重直接取 config.json → weights 里这几个槽位的值。
USAGE_SLOTS: tuple[str, ...] = ("FC", "TB", "Auto", "Brief")

# 单价只有这个槽位的评测接口条目带；其余槽位的成本按变体 id 去它那里取价。
PRICE_SLOT = "Brief"

# 三项数据在评测接口条目里的字段名（scraper 按这些名字读，calculator 按这些名字算）。
USAGE_TOKEN_FIELDS: tuple[str, ...] = ("answerTokens", "reasoningTokens")
USAGE_CACHE_FIELDS: tuple[str, ...] = ("nonCacheInput", "cacheRead", "cacheWrite")
USAGE_PRICE_FIELDS: tuple[str, ...] = (
    "price1mInputTokens", "price1mOutputTokens", "cacheHitPrice", "cacheWritePrice",
)

# Elo 维度的参照模型：把成对判断的 Elo 换算成"对参照模型的胜率"，
# 让这些维度也有真实零点（0 = 永远赢不了），从而能和通过率一起进几何平均。
# 参照取各维中位模型，故"典型水平"落在 50。
# 这里只写模型身份，不写 Elo：每次运行读它当次的 Elo，AA 整体重新居中时差值不变。
ELO_REFS: dict[str, str] = {
    "Brief": "minimax-m4",
    "Literate": "glm-5-3-flash",
    "Scannable": "deepseek-v4-1-flash-1017",
}

# Elo 的定义单位：400 分差 = 10:1 胜算
ELO_SCALE = 400.0


def win_prob(elo: float, ref_elo: float) -> float:
    """相对参照模型的胜率，0-100。"""
    return 100.0 / (1.0 + 10.0 ** ((ref_elo - elo) / ELO_SCALE))


# 虚拟对照条目：把某个模型的指定维度固定成给定值再算一次，用来显示该维的拖累幅度。
# 只有源模型在清单里时才生成；不复用它的分项，只改这里列出的维度。
VIRTUAL_TWINS: dict[str, dict] = {
    "GPT-6 Sol": {
        "suffix": " 说人话版",
        "dims": {"Literate": 50.0, "Scannable": 50.0},
    },
}


def active(slot_key: str) -> Bench:
    """槽位当前指向的条目。找不到就报错。"""
    slot = next((s for s in SLOTS if s.key == slot_key), None)
    if slot is None:
        raise ConfigError(f"未知槽位：{slot_key}")
    b = BENCHMARKS.get(slot.bench)
    if b is None:
        raise ConfigError(f"槽位 {slot_key} 指向的条目不存在：{slot.bench}")
    return b


def versions() -> dict[str, str]:
    """family -> version，供 meta.bench_versions 使用（页头读取该结构）。"""
    out: dict[str, str] = {}
    for slot in SLOTS:
        b = active(slot.key)
        out.setdefault(b.family, b.version)
    return out


def task_counts() -> dict[str, int]:
    """当前启用条目 id -> 任务数，只含记录了任务数的条目（按槽位顺序去重）。"""
    out: dict[str, int] = {}
    for slot in SLOTS:
        b = active(slot.key)
        if b.tasks:
            out.setdefault(b.id, b.tasks)
    return out


def fetch_targets() -> tuple[Bench, ...]:
    """本次需要拉取数据的条目：当前启用的，加上注册表内可能更新的同族条目。

    后者供 audit() 做版本巡检。
    """
    need: dict[str, Bench] = {}
    for slot in SLOTS:
        cur = active(slot.key)
        need[cur.id] = cur
        for b in BENCHMARKS.values():
            if b.family == cur.family and b.order > cur.order:
                need[b.id] = b
    return tuple(need.values())


def validate() -> None:
    """检查口径配置是否自洽，所有问题一次列出。"""
    problems: list[str] = []

    for key, b in BENCHMARKS.items():
        if key != b.id:
            problems.append(f"条目键 {key} 与条目自身的 id {b.id} 不一致")
        if not b.api:
            problems.append(f"{b.id}: 未指定评测接口 slug")
        if not b.field:
            problems.append(f"{b.id}: 未指定字段")
        if b.scale not in ("fraction", "percent", "elo_div20"):
            problems.append(f"{b.id}: 未知的归一化方式 {b.scale}")
        if not isinstance(b.tasks, int) or isinstance(b.tasks, bool) or b.tasks < 0:
            problems.append(f"{b.id}: tasks 应为非负整数，当前 {b.tasks!r}")

    measured: dict[tuple[str, str, str, str], str] = {}
    for b in BENCHMARKS.values():
        combo = (b.family, b.version, b.api, b.field)
        if combo in measured:
            problems.append(
                f"{b.id} 与 {measured[combo]} 是同一测量（{b.family} {b.version} / {b.api} / {b.field}）"
            )
        measured[combo] = b.id

    seen: dict[str, str] = {}
    for slot in SLOTS:
        b = BENCHMARKS.get(slot.bench)
        if b is None:
            problems.append(f"槽位 {slot.key} 指向的条目不存在：{slot.bench}")
            continue
        prev = seen.get(b.family)
        if prev and prev != b.version:
            problems.append(f"{b.family} 在不同槽位指向了不同版本：{prev} / {b.version}")
        seen[b.family] = b.version

    slot_keys = {s.key for s in ALL_SLOTS}
    for name in COMPONENTS:
        if name not in slot_keys:
            problems.append(f"合成因子 {name} 没有对应槽位")

    for key in ELO_REFS:
        slot = next((s for s in SLOTS if s.key == key), None)
        if slot is None:
            problems.append(f"ELO_REFS 的键 {key} 不是槽位")
        else:
            b = BENCHMARKS.get(slot.bench)
            if b is None or b.scale != "elo_div20":
                problems.append(f"ELO_REFS 的键 {key} 指向的条目不是 Elo 标度")

    # 三项数据：槽位要存在、任务数要已记录（否则无法按任务换算）
    for key in USAGE_SLOTS:
        slot = next((s for s in SLOTS if s.key == key), None)
        if slot is None:
            problems.append(f"USAGE_SLOTS 的键 {key} 不是槽位")
            continue
        b = BENCHMARKS.get(slot.bench)
        if b is not None and not b.tasks:
            problems.append(f"USAGE_SLOTS 的 {key} 指向的条目 {b.id} 未记录任务数，无法按任务换算")
    if PRICE_SLOT not in USAGE_SLOTS:
        problems.append(f"PRICE_SLOT {PRICE_SLOT} 不在 USAGE_SLOTS 里")

    if problems:
        raise ConfigError("bench.py 口径配置有误：\n" + "\n".join(f"  {p}" for p in problems))


def check_weights(weights: dict) -> str | None:
    """权重键必须与合成因子完全对应，否则返回问题描述。"""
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


def _dig(obj, path: str):
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
        if cur is None:
            return None
    return cur


def coverage(objects: dict[str, dict], field: str) -> tuple[int, int, dict[str, int]]:
    """返回 (命中数, 总数, 同前缀字段命中数)。

    只统计，不解释原因。同前缀字段用于在命中为 0 时给出可核对的事实：
    按字段路径的第一段取前缀，命中 0 时顺带统计该键下的数值子字段。
    """
    total = len(objects)
    hit = sum(1 for o in objects.values() if isinstance(_dig(o, field), (int, float)))

    head = field.split(".", 1)[0]
    prefix = re.sub(r"\d+$", "", head)
    siblings: dict[str, int] = {}
    if prefix:
        for o in objects.values():
            for key, val in o.items():
                if not key.startswith(prefix):
                    continue
                if isinstance(val, (int, float)):
                    siblings[key] = siblings.get(key, 0) + 1
                elif isinstance(val, dict):
                    for sub, sub_val in val.items():
                        if isinstance(sub_val, (int, float)):
                            name = f"{key}.{sub}"
                            siblings[name] = siblings.get(name, 0) + 1
    return hit, total, dict(sorted(siblings.items()))


def audit(text: str, entries: dict[str, dict[str, dict]],
          focus_slugs: set[str] | None = None) -> list[str]:
    """版本巡检：只报告观察到的事实。

    entries    条目 id -> (slug -> 该评测接口的条目对象)，由 scraper 拉取
    focus_slugs 本次关心的模型 slug（一般是配置里解析出来的那些）
    """
    facts: list[str] = []

    # 1) 注册表内是否有更新的同族条目
    for slot in SLOTS:
        cur = active(slot.key)
        newer = [b for b in BENCHMARKS.values() if b.family == cur.family and b.order > cur.order]
        if not newer:
            continue
        best = max(newer, key=lambda b: b.order)
        objects = entries.get(best.id) or {}
        hit, total, _ = coverage(objects, best.field)
        line = (
            f"{slot.key}: 当前 {cur.id}（字段 {cur.field}）；注册表内另有更新的同族条目 "
            f"{best.id}（接口 {best.api} 字段 {best.field}），本次未启用；该字段命中 {hit}/{total}"
        )
        focus = {s for s in (focus_slugs or set()) if s in objects}
        if focus:
            fh = sum(1 for s in focus if isinstance(_dig(objects[s], best.field), (int, float)))
            line += f"，本次关注模型命中 {fh}/{len(focus)}"
        facts.append(line)

    # 2) 站点 Index 描述里声明的版本
    for family, ver in versions().items():
        fmt = next((b.site_fmt for b in BENCHMARKS.values() if b.family == family and b.site_fmt), "")
        if not fmt:
            continue
        pattern = re.escape(fmt).replace(r"\{v\}", r"([\d.]+)")
        m = re.search(pattern, text)
        if not m:
            facts.append(f"站点 Index 描述中未匹配到 {family} 的版本声明，本次未做站点比对")
            continue
        if m.group(1) != ver:
            facts.append(
                f"站点 Index 描述中出现「{m.group(0)}」，当前启用 "
                f"{next(b.id for b in BENCHMARKS.values() if b.family == family and b.version == ver)}"
            )

    return facts
