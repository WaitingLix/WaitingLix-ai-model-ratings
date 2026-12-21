#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""aa.py — Artificial Analysis 适配层

集中处理 AA 的数据形状：评测接口路径与响应结构、官方评测目录、版本声明、
任务运行数、字段路径命中，以及三项数据的原始字段。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

# AA 方法论页内嵌的官方评测目录，列出各评测的简名、slug 与 deprecated 状态。
CATALOG_PATH = "/methodology/intelligence-benchmarking"

# 三项数据在评测接口条目里的字段名（scraper 按这些名字读，usage.py 按这些名字算）。
TOKEN_FIELDS: tuple[str, ...] = ("answerTokens", "reasoningTokens")
CACHE_FIELDS: tuple[str, ...] = ("nonCacheInput", "cacheRead", "cacheWrite")
PRICE_FIELDS: tuple[str, ...] = (
    "price1mInputTokens", "price1mOutputTokens", "cacheHitPrice", "cacheWritePrice",
)

# 官方简名把版本写在末尾：如“FrontierCode-AA 2.0”“AutomationBench-AA v1.5”。
_VERSION_TAIL = re.compile(r"^(?P<stem>.+?)\s+v?(?P<version>\d+(?:\.\d+)*)$")


class AAError(RuntimeError):
    """AA 目录、接口数据与本项目的声明不符，或 AA 页面结构已变化；需要人工确认。"""


@dataclass(frozen=True)
class Source:
    """一个 AA 评测来源的声明。

    key       项目内的来源标识，用作元数据与日志的键。
    name      来源名主体，须与 AA 官方简名去掉版本号后的部分一致。
    api       该评测在 AA 评测接口里的 slug。
    version   接口 slug 不带版本时要锁定的官方版本；slug 带版本时留空。
    tasks     按任务计的评测写唯一任务数；其余评测留空。
    """

    key: str
    name: str
    api: str
    version: str | None = None
    tasks: int | None = None


@dataclass(frozen=True)
class CatalogEntry:
    """AA 官方评测目录里的一条；short_name 含官方版本标注与展示名。"""

    api: str
    short_name: str
    deprecated: bool


@dataclass(frozen=True)
class VerifiedSource:
    """声明核对通过后的来源信息；label 取官方简名，用作页脚展示。"""

    source: Source
    label: str


def eval_path(api: str) -> str:
    """某评测接口的路径。"""
    return f"/api/evaluations/{api}/models"


def parse_catalog(text: str) -> dict[str, CatalogEntry]:
    """从已还原的 AA 方法论页内嵌数据里解析官方评测目录。"""
    entries: dict[str, CatalogEntry] = {}
    for m in re.finditer(r'"href":"/evaluations/([^"]+)"', text or ""):
        api = m.group(1)
        if api in entries:
            continue
        pos = m.start()
        # 目录条目是内嵌数据里的一段完整 JSON：以 href 定位后，向前找对象开头再整体解析。
        start = text.rfind('{"name":', max(0, pos - 300), pos)
        if start < 0:
            continue
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or obj.get("href") != f"/evaluations/{api}":
            continue
        short_name = obj.get("shortName")
        if not isinstance(short_name, str):
            continue
        entries[api] = CatalogEntry(
            api=api,
            short_name=short_name,
            deprecated=bool(obj.get("deprecated")),
        )
    if not entries:
        raise AAError(f"AA 官方评测目录为空或页面结构已变更（{CATALOG_PATH}）")
    return entries


def split_short_name(short_name: str) -> tuple[str, str | None]:
    """拆出官方简名的名称主体与尾部版本号；官方未标版本时返回 None。"""
    m = _VERSION_TAIL.match(short_name)
    if not m:
        return short_name, None
    return m.group("stem"), m.group("version")


def verify_sources(sources: tuple[Source, ...],
                   catalog: dict[str, CatalogEntry]) -> dict[str, VerifiedSource]:
    """核对来源声明与 AA 官方评测目录，返回来源 key -> 核对后的来源信息。

    版本锁定分两种情况：接口 slug 带版本时由地址锁定；slug 不带版本时由声明里的
    version 锁定。声明与官方目录不符时一次列出全部问题并中止。
    """
    problems: list[str] = []
    verified: dict[str, VerifiedSource] = {}

    for src in sources:
        entry = catalog.get(src.api)
        if entry is None:
            problems.append(
                f"  {src.key}：评测接口 {src.api} 不在 AA 官方评测目录里（{CATALOG_PATH}）；"
                "接口 slug 可能写错，或该评测已下线"
            )
            continue
        if entry.deprecated:
            problems.append(
                f"  {src.key}：{src.api} 在 AA 官方目录里已标记为废弃"
                f"（deprecated，官方名称：{entry.short_name}）；如确认更换来源或版本，请修改 bench.py 的来源声明"
            )
            continue

        stem, official_version = split_short_name(entry.short_name)
        if stem != src.name:
            problems.append(
                f"  {src.key}：声明的来源名“{src.name}”与官方简名“{entry.short_name}”不一致（接口 {src.api}）"
            )

        if src.version is not None:
            if official_version != src.version:
                observed = (
                    f"官方当前为 {entry.short_name}" if official_version
                    else f"官方简名 {entry.short_name} 没有版本号"
                )
                problems.append(
                    f"  {src.key}：登记版本 {src.version}，但 AA {observed}（接口 {src.api}）；"
                    "如确认升级，请修改该来源的版本与任务数"
                )
        elif official_version is not None:
            suffix = "-" + official_version.replace(".", "-")
            if not src.api.endswith(suffix):
                problems.append(
                    f"  {src.key}：AA 官方当前为 {entry.short_name}，接口 {src.api} 的 slug 与这个版本不对应；"
                    "请更新 api；接口不带版本时，在 version 里写明要锁定的版本"
                )

        verified[src.key] = VerifiedSource(source=src, label=entry.short_name)

    if problems:
        raise AAError("评测来源与 AA 官方目录不符，本次不产出：\n" + "\n".join(problems))
    return verified


def verify_tasks(sources: tuple[Source, ...],
                 entries: dict[str, dict[str, dict]]) -> None:
    """接口带 observedTaskCount 时，核对它是登记任务数的整数倍。

    observedTaskCount 是任务运行总次数（例如 100 个任务各跑 3 次为 300），
    与唯一任务数不同，但应是任务数的整数倍。
    """
    problems: list[str] = []
    for src in sources:
        objects = entries.get(src.key) or {}
        values = sorted({
            obj["observedTaskCount"]
            for obj in objects.values()
            if isinstance(obj, dict)
            and isinstance(obj.get("observedTaskCount"), int)
            and not isinstance(obj.get("observedTaskCount"), bool)
        })
        if not values:
            continue
        if src.tasks is None:
            problems.append(
                f"  {src.key}：接口 {src.api} 带 observedTaskCount（{values}），"
                "来源声明里未记录任务数；请补上 tasks"
            )
        elif len(values) != 1 or values[0] <= 0 or values[0] % src.tasks != 0:
            problems.append(
                f"  {src.key}：登记任务数 {src.tasks}，接口 {src.api} 的 observedTaskCount 为 {values}；"
                "运行次数应为任务数的整数倍，请核对版本与任务数"
            )
    if problems:
        raise AAError("接口里的任务运行数与登记任务数不符，本次不产出：\n" + "\n".join(problems))


def parse_eval_models(payload, path: str) -> dict[str, dict]:
    """评测接口返回的数组 -> slug -> 条目对象。"""
    if not isinstance(payload, list) or not payload:
        raise AAError(f"{path} 没有返回模型列表（AA 接口结构可能已变更）")
    by_slug: dict[str, dict] = {}
    for m in payload:
        if not isinstance(m, dict) or not m.get("slug"):
            raise AAError(f"{path} 里有条目缺少 slug（AA 接口结构可能已变更）")
        by_slug[m["slug"]] = m
    return by_slug


def _num(v):
    """只认数值；bool 和其他类型一律视为缺失。"""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def dig(obj, path: str):
    """按 'a.b.c' 取嵌套字段，缺失返回 None。"""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
        if cur is None:
            return None
    return cur


def coverage(objects: dict[str, dict], field: str) -> tuple[int, int, dict[str, int]]:
    """返回三元组（命中数、总数、同前缀字段命中数）。

    只统计。同前缀字段用于在命中为 0 时给出可核对的事实：
    按字段路径的第一段取前缀，命中 0 时顺带统计该键下的数值子字段。
    """
    total = len(objects)
    hit = sum(1 for o in objects.values() if isinstance(dig(o, field), (int, float)))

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


def usage_row(entry: dict, price_entry: dict | None, speed: float | None) -> dict:
    """从评测接口条目、价格条目与输出速度抽取三项数据的原始量。"""
    tokens = entry.get("tokenCounts")
    cache = entry.get("evalCacheTokens")
    row: dict = {"variant_id": entry.get("id")}
    for f in TOKEN_FIELDS:
        row[f] = _num(tokens.get(f)) if isinstance(tokens, dict) else None
    for f in CACHE_FIELDS:
        row[f] = _num(cache.get(f)) if isinstance(cache, dict) else None
    for f in PRICE_FIELDS:
        row[f] = _num(price_entry.get(f)) if isinstance(price_entry, dict) else None
    row["outputSpeed"] = speed
    return row
