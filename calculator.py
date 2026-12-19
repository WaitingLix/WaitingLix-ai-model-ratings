#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
calculator.py — 核心打分逻辑

公式（权重 w 取自 config.json → weights）:
    Lang  = (Literate × Scannable) ** 0.5                  # 嵌套几何平均
    Score = FC^w × TB^w × Auto^w × Brief^w × Lang^w        # 加权几何平均

    所有分项先归一到 0-100，且都有真实零点：通过率 = 解出题目的比例；
    Elo 项折算成对参照模型的胜率，50 表示与参照模型持平。参照见 bench.ELO_REFS。
    缺失数据按 0 处理，总分随之为 0。

三项数据（每任务成本 / 输出 token / 耗时）由 usage.py 换算后挂在每行上。

用法:
    python calculator.py            # 读取 data/raw.json -> 写出 data/results.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_PATH = DATA_DIR / "raw.json"
RESULTS_PATH = DATA_DIR / "results.json"

import bench  # noqa: E402
import usage  # noqa: E402

# wcwidth 与 tabulate 都可用时启用 tabulate 渲染表格。
try:
    import wcwidth  # noqa: F401
    from tabulate import tabulate
except ImportError:
    tabulate = None

DIMS = tuple(s.key for s in bench.SLOTS)
def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_raw() -> tuple[dict, Path]:
    if not RAW_PATH.exists():
        raise SystemExit("[错误] 缺少 data/raw.json，请先运行 python update.py 抓取数据")
    return load_json(RAW_PATH), RAW_PATH


def display_label(name: str, aa_name: str | None) -> str:
    """显示名：AA 名称比配置名多出的「版本/日期后缀」自动带上，
    让 DeepSeek V4.1 Flash 显示成 DeepSeek V4.1 Flash 1017，与官网一致。
    只接纯数字/点号后缀（如 1017、1103）。"""
    if not aa_name:
        return name
    if aa_name.lower().startswith(name.lower()) and len(aa_name) > len(name):
        extra = aa_name[len(name):].strip(" -_()")
        if re.fullmatch(r"[\d.]+", extra or ""):
            return f"{name} {extra}"
    return name


def formula_of(weights: dict[str, float]) -> str:
    """按 weights 的键顺序拼出总分公式，权重按原值显示。"""
    terms = " × ".join(f"{key}^{w}" for key, w in weights.items())
    return f"Score = {terms}"


def compute(raw: dict, cfg: dict) -> dict:
    weights = {k: float(v) for k, v in cfg["weights"].items()}

    problem = bench.check_weights(weights)
    if problem:
        raise SystemExit(f"[配置错误] {problem}")

    total_w = sum(weights.values())
    notes = []
    if abs(total_w - 1.0) > 1e-6:
        notes.append(f"权重合计为 {total_w:.4f}，不等于 1.0，已按配置原样计算。")

    # 三项数据按参与槽位的评分权重加权平均，不另设权重
    usage_weights = {k: weights[k] for k in bench.USAGE_SLOTS}

    models_out = []

    def score_of(vals: dict, lang: float) -> float:
        """加权几何平均。Lang 用未取整的值参与计算。"""
        parts = {
            "FC": vals["FC"],
            "TB": vals["TB"],
            "Auto": vals["Auto"],
            "Brief": vals["Brief"],
            "Lang": lang,
        }
        score = 1.0
        for key, w in weights.items():
            base = parts.get(key, 0.0)
            score *= max(base, 0.0) ** w
        return score

    for name, rec in raw["models"].items():
        vals = {}
        for d in DIMS:
            m = (rec.get("metrics") or {}).get(d) or {}
            v = m.get("value")
            vals[d] = float(v) if isinstance(v, (int, float)) else 0.0

        # 嵌套几何平均：两项的平方根等价于两项相乘后开方
        lang = (max(vals["Literate"], 0.0) * max(vals["Scannable"], 0.0)) ** 0.5
        score = score_of(vals, lang)

        models_out.append(
            {
                "name": name,
                "label": display_label(name, rec.get("aa_name")),
                "aa_name": rec.get("aa_name"),
                "creator": rec.get("creator") or {},
                "aa_slug": rec.get("aa_slug"),
                "match_confidence": rec.get("match_confidence"),
                "dims": {**vals, "Lang": round(lang, 2)},
                "score": round(score, 2),
                "missing": rec.get("missing", []),
                "partial": bool(rec.get("missing")),
                "usage": usage.compute(rec.get("usage"), usage_weights),
            }
        )

    # 虚拟对照：源模型在清单里时，按 bench.VIRTUAL_TWINS 覆盖指定维度再算一行
    for src, spec in bench.VIRTUAL_TWINS.items():
        base = next((m for m in models_out if m["name"] == src), None)
        if base is None:
            continue
        vals = {k: base["dims"][k] for k in DIMS}
        vals.update({k: float(v) for k, v in (spec.get("dims") or {}).items() if k in vals})
        lang = (max(vals["Literate"], 0.0) * max(vals["Scannable"], 0.0)) ** 0.5
        models_out.append(
            {
                **base,
                "name": f"{base['name']}{spec['suffix']}",
                "label": f"{base.get('label') or base['name']}{spec['suffix']}",
                "dims": {**vals, "Lang": round(lang, 2)},
                "score": round(score_of(vals, lang), 2),
                "virtual": True,
                "virtual_of": base["name"],
            }
        )

    models_out.sort(key=lambda x: x["score"], reverse=True)

    for i, row in enumerate(models_out, start=1):
        row["rank"] = i

    spread = round(models_out[0]["score"] - models_out[-1]["score"], 2) if len(models_out) > 1 else 0.0
    return {
        "meta": {
            **raw.get("meta", {}),
            "calculated_at": datetime.now().isoformat(timespec="seconds"),
            "formula": formula_of(weights),
            "formula_note": "Lang = sqrt(Literate × Scannable)；Brief/Literate/Scannable 由 Elo 折算为对参照模型的胜率",
            "weights": weights,
            "notes": notes,
            "rank_spread": spread,
        },
        "models": models_out,
    }


def print_table(res: dict) -> None:
    meta = res["meta"]
    print("")
    print(f"数据来源: {meta.get('source', '?')}" + ("  [降级备份]" if meta.get("degraded") else ""))
    print(f"抓取时间: {meta.get('fetched_at', '?')}   计算时间: {meta['calculated_at']}")
    print("")
    if tabulate is not None:
        headers = ["#", "模型", "FC", "TB", "Auto", "Brief", "Lang", "总分"]
        align = ["right", "left"] + ["right"] * 6
        rows = []
        for r in res["models"]:
            d = r["dims"]
            star = "*" if r["partial"] else ""
            rows.append([
                r["rank"], r["name"], f"{d['FC']:.1f}", f"{d['TB']:.1f}",
                f"{d['Auto']:.1f}", f"{d['Brief']:.1f}", f"{d['Lang']:.1f}",
                f"{r['score']:.2f}{star}",
            ])
        print(tabulate(rows, headers=headers, tablefmt="pretty", colalign=align))
    else:
        hdr = f"{'#':>3} {'模型':<20}{'FC':>7}{'TB':>7}{'Auto':>7}{'Brief':>7}{'Lang':>7}{'总分':>9}"
        print(hdr)
        print("-" * len(hdr))
        for r in res["models"]:
            d = r["dims"]
            star = "*" if r["partial"] else " "
            print(
                f"{r['rank']:>3} {r['name']:<20}{d['FC']:>7.1f}{d['TB']:>7.1f}{d['Auto']:>7.1f}"
                f"{d['Brief']:>7.1f}{d['Lang']:>7.1f}{r['score']:>9.2f}{star}"
            )
    print("")
    if any(r["partial"] for r in res["models"]):
        print("* 该模型存在缺失维度，缺失项已按 0 计入，总分归零。")
    for w in meta.get("warnings", []):
        print(f"! {w}")
    for n in meta.get("notes", []):
        print(f"! {n}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="计算 AI 模型综合评分")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    cfg = load_json(ROOT / "config.json")
    try:
        bench.validate()
    except bench.ConfigError as e:
        print(f"[配置错误] {e}")
        return 1
    raw, raw_path = load_raw()
    res = compute(raw, cfg)
    res["meta"]["raw_file"] = raw_path.name

    DATA_DIR.mkdir(exist_ok=True)
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)

    if not args.quiet:
        print_table(res)
        print(f"\n已写入 {RESULTS_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
