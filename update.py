#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
update.py — 一条命令跑完「抓取 → 计算 → (可选) 启动网页」，并管理模型清单

    python update.py                     # 更新评分（抓取 + 计算）
    python update.py add "GPT-6.3"       # 新增模型（可多个）
    python update.py probe "GPT-6.3"     # 试算：抓取 + 计算，结果只打印
    python update.py remove "Step 5"     # 删除模型
    python update.py list                # 查看当前模型清单
    python update.py --allow-degraded    # 抓取失败时用上次快照出页（会标注降级）
"""
from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"

sys.path.insert(0, str(ROOT))
import bench  # noqa: E402
import calculator  # noqa: E402
import scatter  # noqa: E402
import scraper  # noqa: E402


def load_cfg() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_cfg(cfg: dict) -> None:
    cfg["updated_at"] = __import__("datetime").date.today().isoformat()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def cmd_list() -> int:
    cfg = load_cfg()
    for i, m in enumerate(cfg["models"], 1):
        state = "" if m.get("enabled", True) else "  (已停用)"
        slug = f"  → {m['aa_slug']}" if m.get("aa_slug") else ""
        print(f"{i:>2}. {m['name']}{slug}{state}")
    print(f"\n共 {len(cfg['models'])} 个模型")
    return 0


def _print_candidates(name: str, cands: list[dict]) -> None:
    print(f"\n「{name}」在 AA 上有多个相近版本，请确认：")
    print(f"  {'AA 名称':<34}{'发布日期':<13}{'状态':<8}slug")
    for c in cands[:6]:
        state = "已废弃" if c["deprecated"] else "有效"
        print(f"  {c['name']:<34}{c['date'] or '—':<13}{state:<8}{c['slug']}")
    print(f'  用法：python update.py add "{name}" --slug <slug>')


def cmd_check(names: list[str] | None = None) -> int:
    """校验名字能否对上 AA，并显示会匹配到哪个版本。"""
    cfg = load_cfg()
    try:
        releases, known = scraper.fetch_catalog(cfg)
    except Exception as e:
        print(f"[无法校验] {e}")
        return 1

    targets = names or [m["name"] for m in cfg["models"]]
    print(f"\n{'配置名':<24}{'匹配到':<36}{'日期':<12}{'状态'}")
    print("-" * 92)
    bad = 0
    for n in targets:
        cm = next((m for m in cfg["models"] if m["name"] == n), {"name": n, "aa_slug": None, "aliases": []})
        r = scraper.resolve_slug(cm, releases, known)
        if not r["slug"]:
            print(f"{n:<24}{'✗ 未找到':<36}{'—':<12}需手动指定 aa_slug")
            bad += 1
            continue
        state = "已废弃" if r["deprecated"] else ("有数据" if r["has_data"] else "无评测数据")
        print(f"{n:<24}{r['name'][:34]:<36}{(r['release_date'] or '—'):<12}{state}")
        if r["note"]:
            bad += 1
            print(f"{'':<24}  ! {r['note']}")
    print(f"\n{len(targets)} 个模型，{bad} 个需要留意。")
    return 0


MATCH_KIND = {
    "exact": "精确匹配",
    "prefix": "前缀匹配",
    "fuzzy": "模糊匹配",
    "pinned": "手工指定",
}


def cmd_probe(names: list[str], slug: str | None = None) -> int:
    """试算：跑一遍抓取与计算，结果只打印到控制台，配置、数据与页面保持原样。

    清单里已有的模型按原条目试算，其余的临时追加一条。
    """
    cfg = load_cfg()
    listed = {m["name"].lower(): m["name"] for m in cfg["models"] if m.get("enabled", True)}
    targets = [listed.get(n.lower(), n) for n in names]
    extra = [
        {"name": n, "aa_slug": slug, "aliases": [], "enabled": True}
        for n in targets
        if n.lower() not in listed
    ]
    probe_cfg = {**cfg, "models": [*cfg["models"], *extra]}

    try:
        raw = scraper.scrape(probe_cfg)
        res = calculator.compute(raw, probe_cfg)
    except Exception as e:
        print(f"[试算失败] {type(e).__name__}: {e}")
        return 1

    for n in targets:
        _print_probe(n, raw, res)
    return 0


def _print_probe(name: str, raw: dict, res: dict) -> None:
    """打印一个模型的匹配结果、六个槽位、总分与三项数据。"""
    rec = raw["models"][name]
    row = next(m for m in res["models"] if m["name"] == name)
    missing = set(rec["missing"])
    usage = row["usage"]

    if rec["aa_slug"]:
        parts = [f"{rec['aa_name']}（{rec['aa_slug']}）"]
        if rec["release_date"]:
            parts.append(f"{rec['release_date']} 发布")
        parts.append(MATCH_KIND.get(rec["match_kind"], rec["match_kind"]))
        if rec["deprecated"]:
            parts.append("已废弃")
        match = "，".join(parts)
    else:
        match = f"未找到（模糊最高分 {rec['match_confidence']}）"

    slots = "  ".join(
        f"{s.code} 缺" if s.key in missing else f"{s.code} {rec['metrics'][s.key]['value']:.1f}"
        for s in bench.SLOTS
    )
    three = "  ".join(
        f"{label} 缺" if metric in usage["missing"] else f"{label} {fmt(usage[metric])}"
        for label, metric, fmt in (
            ("成本", "cost", scatter.fmt_cost),
            ("输出 token", "tokens", scatter.fmt_tokens),
            ("耗时", "seconds", lambda v: scatter.fmt_minutes(v / 60)),
        )
    )

    print(name)
    print(f"  匹配  {match}")
    print(f"  槽位  {slots}")
    print(f"  总分  {row['score']:.2f}  Lang {row['dims']['Lang']:.1f}  "
          f"名次 {row['rank']} / {len(res['models'])}（含本次试算的模型）")
    print(f"  三项  {three}")
    # 告警文本以「模型名: 」开头。
    for w in raw["meta"]["warnings"]:
        if w.startswith(f"{name}: "):
            print(f"  告警  {w.removeprefix(f'{name}: ')}")
    print()


def cmd_add(names: list[str], slug: str | None = None, force: bool = False) -> int:
    cfg = load_cfg()

    if cfg.get("proxy", {}).get("enabled", True) and not scraper.check_proxy(cfg):
        print(f"[代理未启动] 127.0.0.1:{cfg['proxy'].get('port')} 不可用，无法校验模型名。")
        print("  请先打开代理；确认无误后可用 --force 跳过校验直接添加。")
        if not force:
            return 1

    releases, known = [], set()
    if not force or slug:
        try:
            releases, known = scraper.fetch_catalog(cfg)
        except Exception as e:
            print(f"[校验失败] {e}")
            if not force:
                print("  未做改动。确认要跳过校验请加 --force")
                return 1

    existing = {m["name"].lower() for m in cfg["models"]}
    added = []
    for n in names:
        if n.lower() in existing:
            print(f"已存在，跳过: {n}")
            continue

        if slug:
            if releases and slug not in {r["slug"] for r in releases}:
                print(f"✗ {n}: AA 上不存在 slug「{slug}」，未添加")
                continue
            cfg["models"].append({"name": n, "aa_slug": slug, "aliases": [], "enabled": True})
            added.append(n)
            print(f"✓ {n} -> {slug}（手动指定）")
            continue

        if not releases:
            cfg["models"].append({"name": n, "aa_slug": None, "aliases": [], "enabled": True})
            added.append(n)
            print(f"✓ {n}（未校验，--force）")
            continue

        cm = {"name": n, "aa_slug": None, "aliases": []}
        cands = scraper.candidates(cm, releases)
        if not cands:
            keys = [scraper.norm(n)]
            near = sorted(
                ((max(difflib.SequenceMatcher(None, k, scraper.norm(r.get('name', ''))).ratio() for k in keys), r) for r in releases),
                key=lambda x: -x[0],
            )
            near = [(sc, r) for sc, r in near if sc >= 0.5][:3]
            print(f"✗ {n}: AA 上找不到该模型，未添加。")
            if near:
                print("  最接近的是：" + "、".join(f"{r['name']}（{r.get('releaseDate')}）" for _, r in near))
            else:
                print("  没有相近的候选，请先在 AA 站内确认模型名。")
            print(f'  确认无误可指定：python update.py add "{n}" --slug <slug>')
            continue

        r = scraper.resolve_slug(cm, releases, known)
        ambiguous = len(cands) > 1 and r["kind"] != "exact"
        if ambiguous:
            _print_candidates(n, cands)
            print("  未添加，请用 --slug 明确指定。")
            continue

        cfg["models"].append(
            {"name": n, "aa_slug": r["slug"], "aliases": [], "enabled": True}
        )
        added.append(n)
        flag = "（已废弃，建议换新版）" if r["deprecated"] else ""
        print(f"✓ {n} -> {r['name']}（{r['release_date'] or '日期未知'}）{flag}")
        if r["note"]:
            print(f"  ! {r['note']}")

    if added:
        save_cfg(cfg)
        print("已新增: " + ", ".join(added), flush=True)
    return 0 if added else 1


def cmd_remove(names: list[str]) -> int:
    cfg = load_cfg()
    targets = {n.lower() for n in names}
    keep, removed = [], []
    for m in cfg["models"]:
        if m["name"].lower() in targets:
            removed.append(m["name"])
        else:
            keep.append(m)
    if not removed:
        print("清单里没有: " + ", ".join(names))
        return 1
    cfg["models"] = keep
    save_cfg(cfg)
    print("已删除: " + ", ".join(removed), flush=True)
    return 0


def run(cmd: list[str]) -> int:
    return subprocess.call(cmd, cwd=ROOT)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AI 模型评分更新器")
    ap.add_argument("action", nargs="?", choices=["add", "remove", "list", "check", "probe"],
                    help="模型清单操作与试算")
    ap.add_argument("names", nargs="*", help="模型名称")
    ap.add_argument("--allow-degraded", action="store_true",
                    help="抓取失败时用上次成功的快照出页（页面会标注降级）")
    ap.add_argument("--no-export", action="store_true", help="不生成静态网页")
    ap.add_argument("--open", action="store_true", help="生成后用默认浏览器打开静态页")
    ap.add_argument("--slug", help="add / probe 时手动指定 AA slug")
    ap.add_argument("--force", action="store_true", help="add 时跳过校验")
    args = ap.parse_args(argv)

    if args.action == "list":
        return cmd_list()
    if args.action == "check":
        return cmd_check(args.names or None)
    if args.action == "probe":
        if not args.names:
            print('请给出模型名，例如: python update.py probe "GPT-6.3 Astra"')
            return 1
        return cmd_probe(args.names, slug=args.slug)
    if args.action == "add":
        if not args.names:
            print("请给出模型名，例如: python update.py add \"GPT-6.3\"")
            return 1
        if cmd_add(args.names, slug=args.slug, force=args.force) != 0:
            return 1
    elif args.action == "remove":
        if not args.names:
            print("请给出模型名，例如: python update.py remove \"Step 5\"")
            return 1
        if cmd_remove(args.names) != 0:
            return 1

    cmd = [sys.executable, "scraper.py"] + (["--allow-degraded"] if args.allow_degraded else [])
    rc = run(cmd)
    if rc == 3:
        print("\n未更新：抓取失败，页面保持原样。")
        return 3
    if rc not in (0, 2):  # 2 = 降级但可用
        return rc
    rc = run([sys.executable, "calculator.py"])
    if rc != 0:
        return rc

    if not args.no_export:
        rc = run([sys.executable, "exporter.py"])
        if rc != 0:
            print("[警告] 静态网页导出失败")
        else:
            # GitHub Pages 用的轻量版：图表库走 CDN，约 30 KB
            run([sys.executable, "exporter.py", "--no-inline", "-o", "docs/index.html"])

    if args.open:
        import webbrowser
        import exporter
        webbrowser.open(exporter.DEFAULT_OUT.resolve().as_uri())

    import exporter
    print(f"\n完成。本地成品: {exporter.DEFAULT_OUT.name}（离线可开，4.8 MB）")
    print("在线版本: docs/index.html（走 CDN，提交后 GitHub Pages 自动发布）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
