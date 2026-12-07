# -*- coding: utf-8 -*-
"""
table.py — 排行榜表格的 HTML 渲染

存在缺失维度的模型：模型名标红 + 缺失分项标红，避免低分被误读为真实水平。
"""

import html
import json
from pathlib import Path

import bench

_LOGO_CACHE: dict | None = None


def load_logos() -> dict:
    """读取 assets/logos.json（厂商 slug -> data URI）。缺失时返回空字典，不影响表格。"""
    global _LOGO_CACHE
    if _LOGO_CACHE is None:
        path = Path(__file__).resolve().parent / "assets" / "logos.json"
        try:
            _LOGO_CACHE = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _LOGO_CACHE = {}
    return _LOGO_CACHE

CSS_BASE = """
.rt-scroll{overflow-x:auto; margin:0 -4px}
.rtable{width:100%; border-collapse:collapse; font-size:.86rem;
        font-variant-numeric:tabular-nums; min-width:900px}
.rtable th,.rtable td{padding:9px 10px; border-bottom:1px solid var(--t-line);
        text-align:right; white-space:nowrap}
.rtable th{font-size:.73rem; font-weight:600; color:var(--t-muted); letter-spacing:.04em;
        border-bottom:1px solid var(--t-headline)}
.rtable th.c-rank,.rtable td.c-rank{text-align:center; width:38px}
.rtable th.c-name,.rtable td.c-name{text-align:left}
.rtable td.c-name{font-weight:600}
.rtable tbody tr:hover td{background:var(--t-hover)}
.rtable .rt-score b{font-variant-numeric:tabular-nums; margin-right:9px}
.rt-bar{display:inline-block; width:62px; height:6px; border-radius:3px;
        background:var(--t-track); vertical-align:middle; overflow:hidden}
.rt-bar i{display:block; height:100%; border-radius:3px;
        background:linear-gradient(90deg,#5b8ef7,var(--t-accent))}
.rt-miss{color:var(--t-miss) !important; font-weight:700}
.rt-name-miss{color:var(--t-miss) !important}
.rt-up{color:#12a37a} .rt-down{color:#dc5324} .rt-new{color:var(--t-muted); font-size:.78rem}
.rt-top td.c-rank{color:var(--t-accent); font-weight:700}
.rt-flag{cursor:help; margin-left:4px; color:var(--t-miss); font-size:.85em}
.rtable tbody tr.rt-virtual td{background:var(--t-virt-bg)}
.rtable tbody tr.rt-virtual:hover td{background:var(--t-virt-bg)}
.rtable tr.rt-virtual td.c-rank{border-left:3px solid var(--t-virt); color:var(--t-virt)}
.rtable tr.rt-virtual td.c-name{color:var(--t-virt)}
.rtable tr.rt-virtual td.c-name, .rtable tr.rt-virtual td.c-rank{font-style:italic}
.rtable tr.rt-virtual .rt-bar i{background:var(--t-virt)}
.rt-logo{width:15px; height:15px; object-fit:contain; vertical-align:-3px;
         margin-right:7px; border-radius:3px; background:var(--logo-bg, transparent)}
"""

# 颜色跟随页面 CSS 变量，深色主题下自动同步；括号内为兜底值。
CSS_LIGHT = CSS_BASE + """
.rtable{--t-line:var(--line,#e4e8ee); --t-headline:var(--line2,#d8dee7);
        --t-muted:var(--muted,#5f6b7a); --t-hover:var(--hover,#f7f9fc);
        --t-track:var(--track,#e9edf3); --t-miss:var(--miss,#c0392b);
        --t-accent:var(--accent,#2f6fed); --logo-bg:var(--logo-plate,transparent);
        --t-virt:var(--virtual,#7048c8); --t-virt-bg:var(--virtual-bg,#f4f0fc)}
"""

HEADERS = tuple(s.code for s in bench.SLOTS) + (bench.LANG.code,)


def render(models: list[dict], logos: dict | None = None) -> str:
    logos = load_logos() if logos is None else logos
    rows = []
    for i, m in enumerate(models):
        d = m["dims"]
        missing = set(m.get("missing") or [])
        partial = bool(m.get("partial"))
        cls = "rt-top" if m["rank"] == 1 else ""
        if m.get("virtual"):
            cls = (cls + " rt-virtual").strip()

        name_cls = "c-name rt-name-miss" if partial else "c-name"
        creator = m.get("creator") or {}
        logo_uri = logos.get(creator.get("slug") or "", "")
        icon = (
            f'<img class="rt-logo" src="{logo_uri}" alt="" '
            f'title="{html.escape(creator.get("name") or "")}" loading="lazy">'
            if logo_uri
            else ""
        )
        flag = (
            f'<span class="rt-flag" title="缺失：{html.escape("/".join(sorted(missing)))}，'
            f'按 0 计入，该行总分归零">⚠</span>'
            if partial
            else ""
        )

        cells = []
        for key in HEADERS:
            v = d[key]
            mark = ""
            if key in missing:
                mark = " rt-miss"
            elif key == "Lang" and ({"Literate", "Scannable"} & missing):
                mark = " rt-miss"
            tip = ' title="AA 上无该项数据，按 0 计入"' if mark else ""
            cells.append(f'<td class="{mark.strip()}" data-label="{key}"{tip}>{v:.1f}</td>')

        pct = max(0.0, min(100.0, m["score"]))
        rows.append(
            f'<tr class="{cls}">'
            f'<td class="c-rank">{m["rank"]}</td>'
            f'<td class="{name_cls}">{icon}{html.escape(m.get("label") or m["name"])}{flag}</td>'
            f'<td class="rt-score" data-label="总分"><b>{m["score"]:.2f}</b>'
            f'<span class="rt-bar"><i style="width:{pct:.1f}%"></i></span></td>'
            + "".join(cells)
            + "</tr>"
        )

    head = (
        '<tr><th class="c-rank">#</th><th class="c-name">模型</th><th class="rt-score">总分</th>'
        + "".join(f"<th>{h}</th>" for h in HEADERS)
        + "</tr>"
    )
    return (
        f'<div class="rt-scroll"><table class="rtable"><thead>{head}</thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )
