#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""usage.py — 三项数据（每任务成本 / 输出 token / 耗时）的换算与汇总

只做算术，不读文件、不发请求。原始量由 scraper.build_usage 取好，任务数在 bench.py。
"""
from __future__ import annotations

import bench

# 汇总后的三项，顺序即页面展示顺序
METRICS: tuple[str, ...] = ("cost", "tokens", "seconds")


def _num(v):
    """只认数值，bool 与其它类型一律当作没有。"""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def per_task(row: dict | None, tasks: int) -> dict[str, float | None]:
    """单个槽位的每任务成本 / 输出 token / 耗时（秒）。取不到的项为 None。"""
    out: dict[str, float | None] = {m: None for m in METRICS}
    if not row or not tasks:
        return out

    answer = _num(row.get("answerTokens"))
    reasoning = _num(row.get("reasoningTokens"))
    if answer is None or reasoning is None:
        return out
    output = answer + reasoning
    out["tokens"] = output / tasks

    speed = _num(row.get("outputSpeed"))
    if speed:
        out["seconds"] = out["tokens"] / speed

    prices = {f: _num(row.get(f)) for f in bench.USAGE_PRICE_FIELDS}
    if all(v is None for v in prices.values()):
        return out
    p_in = prices["price1mInputTokens"]
    p_out = prices["price1mOutputTokens"]
    p_hit = prices["cacheHitPrice"] if prices["cacheHitPrice"] is not None else p_in
    p_write = prices["cacheWritePrice"] if prices["cacheWritePrice"] is not None else p_in
    cache = {f: _num(row.get(f)) for f in bench.USAGE_CACHE_FIELDS}
    if None in (p_in, p_out, p_hit, p_write) or None in cache.values():
        return out

    out["cost"] = (
        cache["cacheRead"] * p_hit
        + cache["cacheWrite"] * p_write
        + cache["nonCacheInput"] * p_in
        + output * p_out
    ) / 1e6 / tasks
    return out


def compute(raw_usage: dict | None, weights: dict[str, float]) -> dict:
    """原始量 -> 每槽位每任务值 + 加权汇总。

    weights 是 config.json → weights 里参与三项的那几个槽位。四个槽位都有值才汇总。
    """
    raw_usage = raw_usage or {}
    per_eval: dict[str, dict[str, float | None]] = {}
    for key in bench.USAGE_SLOTS:
        per_eval[key] = per_task(raw_usage.get(key), bench.active(key).tasks)

    result: dict = {"per_eval": per_eval}
    missing: list[str] = []
    for metric in METRICS:
        vals = [per_eval[key][metric] for key in bench.USAGE_SLOTS]
        if any(v is None for v in vals):
            result[metric] = None
            missing.append(metric)
            continue
        result[metric] = sum(
            weights[key] * per_eval[key][metric] for key in bench.USAGE_SLOTS
        ) / sum(weights[key] for key in bench.USAGE_SLOTS)
    result["missing"] = missing
    return result
