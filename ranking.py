#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ranking.py — 综合排名的柱状图

每个模型一根柱：柱高是总分（纵轴 0–100），柱身用厂商色，柱上标总分。
柱子下面依次是厂商 logo、斜放的名字、逐项细项分数；细项的行标签在左侧，各列与柱子对齐。

厂商色在深浅底上的可读性由 palette.py 统一处理：页面只带 data-color，脚本按当前主题上色。

对外接口：
    TUNING      可调参数
    CSS / JS    页面片段用的样式与脚本
    render()    models -> 图表 HTML
"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path

import bench

_LOGO_CACHE: dict | None = None


def load_logos() -> dict:
    """读取 assets/logos.json（厂商 slug -> data URI）。缺失时返回空字典，不影响图表。"""
    global _LOGO_CACHE
    if _LOGO_CACHE is None:
        path = Path(__file__).resolve().parent / "assets" / "logos.json"
        try:
            _LOGO_CACHE = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _LOGO_CACHE = {}
    return _LOGO_CACHE


TUNING = {
    "bar_height": 260,    # 柱区高度（像素）；纵轴固定 0–100
    "grid_step": 20,      # 网格线与纵轴刻度的间隔（分），需整除 100
    "col_min": 36,        # 每列最小宽度（像素），放不下时横向滚动
    "bar_ratio": 0.64,    # 柱宽占列宽的比例
    "score_pos": 0.4,     # 柱上数字的底边距柱底的比例；柱内放不下时挪到柱顶上方
    "name_angle": 60,     # 名字的倾斜角度（度）
    "name_max": 100,      # 名字折行前的最大宽度（像素）
    "side_w": 56,         # 左侧行标签列的宽度（像素）
}

_NAME_LINE = 13     # 名字的行高（像素）
_SCORE_LINE = 16    # 柱上数字的行高（像素）

HEADERS = tuple(s.code for s in bench.SLOTS) + (bench.LANG.code,)


def _name_height() -> int:
    """名字区的高度：斜放的文字块最多折三行，取其竖直方向的跨度。"""
    ang = math.radians(TUNING["name_angle"])
    return math.ceil(
        TUNING["name_max"] * math.sin(ang) + 3 * _NAME_LINE * math.cos(ang)
    ) + 4


CSS = """
.rk-scroll{overflow-x:auto; overflow-y:hidden}
.rk{display:flex; align-items:stretch; padding-right:var(--rk-pad);
    min-width:calc(var(--rk-side-w) + var(--rk-n) * var(--rk-col-min) + var(--rk-pad))}
.rk-side{flex:0 0 var(--rk-side-w); width:var(--rk-side-w)}
.rk-plot{flex:1 1 auto; display:flex; min-width:0}
.rk-col{flex:1 1 0; min-width:var(--rk-col-min); display:flex; flex-direction:column}
.rk-col:hover{background:var(--hover)}
.rk-col.virt{background:var(--virtual-bg)}
.rk-rank{height:16px; line-height:16px; text-align:center; font-size:.66rem; color:var(--muted);
         font-variant-numeric:tabular-nums}
.rk-bar,.rk-axis{position:relative; height:var(--rk-bar-h)}
.rk-bar{display:flex; align-items:flex-end; justify-content:center;
        background:linear-gradient(to top,var(--line) 1px,transparent 1px) bottom/100% 100% no-repeat,
                   linear-gradient(to bottom,var(--line2) 0,var(--line2) 1px,transparent 1px)
                   bottom/100% var(--rk-step) repeat-y}
.rk-fill{position:relative; width:var(--rk-bar-w); min-width:26px; border-radius:3px 3px 0 0}
.rk-val{position:absolute; left:50%; bottom:var(--rk-score-pos); transform:translateX(-50%);
        font-size:.7rem; font-weight:700; line-height:var(--rk-score-line); color:#fff; white-space:nowrap;
        font-variant-numeric:tabular-nums}
.rk-bar.out .rk-val{bottom:calc(100% + 4px); color:var(--muted)}
.rk-axis i{position:absolute; right:8px; transform:translateY(50%); font-size:.66rem;
           font-style:normal; color:var(--muted); font-variant-numeric:tabular-nums}
.rk-logo{height:24px; display:grid; place-items:center}
.rk-logo img{width:16px; height:16px; object-fit:contain; border-radius:3px; background:var(--logo-plate)}
.rk-name{position:relative; height:var(--rk-name-h)}
/* 名字块绕右边缘中点斜放：名字块的水平中心落在柱心正下方，第一行的顶边贴着名字区顶部。
   脚本按每个名字的实际宽度逐个定位；这里的值是脚本没运行时的兜底，按最宽的名字算 */
.rk-name>span{position:absolute; right:calc(50% - var(--rk-name-max) * var(--rk-cos) / 2);
              top:calc(2px + var(--rk-line) * var(--rk-cos) / 2);
              width:max-content; max-width:var(--rk-name-max); text-align:center; overflow-wrap:anywhere;
              transform-origin:right center;
              transform:translateY(-50%) rotate(calc(var(--rk-angle) * -1));
              font-size:.72rem; line-height:var(--rk-line); color:var(--ink)}
.rk-name.miss>span{color:var(--miss)}
.rk-name.virt>span{color:var(--virtual); font-style:italic}
.rk-flag{cursor:help; margin-left:3px; color:var(--miss)}
.rk-dim{height:22px; line-height:22px; border-top:1px solid var(--line); text-align:center;
        font-size:.72rem; font-variant-numeric:tabular-nums; white-space:nowrap}
.rk-side .rk-dim{text-align:right; padding-right:8px; color:var(--muted); font-weight:600}
.rk-dim.miss{color:var(--miss); font-weight:700}
@media (max-width:640px){
  .rk-scroll{margin:0 -14px; padding:0 14px; -webkit-overflow-scrolling:touch}
  .rk-side .rk-dim{position:sticky; left:0; z-index:2; margin-left:-14px; padding-left:14px;
                   background:var(--card)}
}
"""


JS = r"""
(function(){
  var root = document.getElementById('rk');
  if(!root) return;
  var P = AMRPalette;
  var cs = getComputedStyle(root);
  var ANG = parseFloat(cs.getPropertyValue('--rk-angle')) * Math.PI / 180;
  var COS = Math.cos(ANG), SIN = Math.sin(ANG);
  var COL_MIN = parseFloat(cs.getPropertyValue('--rk-col-min'));

  // 名字块绕右边缘中点斜放，这个中点离名字块的水平中心正好半个名字宽。
  // 按每个名字的实际宽度把它摆到柱子正下方，名字多长视觉重心都在柱心。
  function layout(){
    var last = null;
    Array.prototype.forEach.call(root.querySelectorAll('.rk-name>span'), function(el){
      var w = el.offsetWidth, h = el.offsetHeight;
      el.style.right = 'calc(50% - ' + (w * COS / 2).toFixed(2) + 'px)';
      el.style.top = (2 + h * COS / 2).toFixed(2) + 'px';
      last = {w: w, h: h};
    });
    // 最后一个名字最靠右：超出半列的部分由右侧留白吸收，多留 2px 容纳文字行框的溢出
    root.style.setProperty('--rk-pad',
      (Math.max(0, last.w * COS / 2 + last.h * SIN / 2 - COL_MIN / 2) + 2).toFixed(2) + 'px');
  }

  // 柱身与柱上数字的颜色按当前主题现算：深色底上把看不清的厂商色提亮，数字挑黑字或白字
  function paint(){
    var t = P.theme();
    Array.prototype.forEach.call(root.querySelectorAll('.rk-fill'), function(el){
      var c = P.legible(el.dataset.color, 1, t.card);
      el.style.background = P.rgba(c, 1);
      var val = el.querySelector('.rk-val');
      if(val && !el.parentNode.classList.contains('out')) val.style.color = P.inkOn(c, 1, t.card);
    });
  }
  layout();
  paint();
  window.addEventListener('amr-theme', paint);
})();
"""


def render(models: list[dict], logos: dict | None = None) -> str:
    """生成排名柱状图的 HTML。"""
    logos = load_logos() if logos is None else logos
    t = TUNING

    cols = []
    for m in models:
        d = m["dims"]
        missing = set(m.get("missing") or [])
        partial = bool(m.get("partial"))
        virtual = bool(m.get("virtual"))
        creator = m.get("creator") or {}
        color = html.escape(creator.get("color") or "#888888")
        logo_uri = logos.get(creator.get("slug") or "", "")
        icon = (
            f'<img src="{logo_uri}" alt="" title="{html.escape(creator.get("name") or "")}" loading="lazy">'
            if logo_uri
            else ""
        )
        flag = (
            f'<span class="rk-flag" title="缺失：{html.escape("/".join(sorted(missing)))}，'
            f'按 0 计入，总分归零">⚠</span>'
            if partial
            else ""
        )

        score = float(m["score"])
        pct = max(0.0, min(100.0, score))
        bar_px = pct / 100 * t["bar_height"]
        out = " out" if bar_px * t["score_pos"] + _SCORE_LINE > bar_px else ""

        dims = []
        for key in HEADERS:
            miss = key in missing or (key == "Lang" and {"Literate", "Scannable"} & missing)
            tip = ' title="AA 上无该项数据，按 0 计入"' if miss else ""
            dims.append(f'<div class="rk-dim{" miss" if miss else ""}"{tip}>{d[key]:.1f}</div>')

        col_cls = "rk-col virt" if virtual else "rk-col"
        name_cls = "rk-name" + (" miss" if partial else "") + (" virt" if virtual else "")
        cols.append(
            f'<div class="{col_cls}">'
            f'<div class="rk-rank">{m["rank"]}</div>'
            f'<div class="rk-bar{out}" title="总分 {score:.2f}">'
            f'<div class="rk-fill" data-color="{color}" style="height:{pct:.2f}%;background:{color}">'
            f'<b class="rk-val">{score:.1f}</b></div></div>'
            f'<div class="rk-logo">{icon}</div>'
            f'<div class="{name_cls}"><span>{html.escape(m.get("label") or m["name"])}{flag}</span></div>'
            + "".join(dims)
            + "</div>"
        )

    ticks = "".join(
        f'<i style="bottom:{v * t["bar_height"] / 100:g}px">{v}</i>'
        for v in range(0, 101, t["grid_step"])
    )
    labels = "".join(f'<div class="rk-dim">{h}</div>' for h in HEADERS)
    ang = math.radians(t["name_angle"])
    cos, sin = math.cos(ang), math.sin(ang)
    # 右侧留白兜住最后一个名字超出半列的部分；脚本会按它的实际宽度重算，这里按最宽、三行的名字算
    pad = max(0.0, t["name_max"] * cos / 2 + 3 * _NAME_LINE * sin / 2 - t["col_min"] / 2) + 2
    style = (
        f"--rk-n:{len(models)};--rk-side-w:{t['side_w']}px;--rk-col-min:{t['col_min']}px;"
        f"--rk-bar-h:{t['bar_height']}px;--rk-step:{t['bar_height'] * t['grid_step'] / 100:g}px;"
        f"--rk-bar-w:{t['bar_ratio'] * 100:g}%;"
        f"--rk-score-pos:{t['score_pos'] * 100:g}%;--rk-score-line:{_SCORE_LINE}px;"
        f"--rk-angle:{t['name_angle']}deg;"
        f"--rk-name-max:{t['name_max']}px;--rk-name-h:{_name_height()}px;"
        f"--rk-line:{_NAME_LINE}px;--rk-cos:{cos:.4f};--rk-sin:{sin:.4f};--rk-pad:{pad:g}px"
    )
    return (
        f'<div class="rk-scroll"><div class="rk" id="rk" style="{style}">'
        f'<div class="rk-side"><div class="rk-rank"></div><div class="rk-axis">{ticks}</div>'
        f'<div class="rk-logo"></div><div class="rk-name"></div>{labels}</div>'
        f'<div class="rk-plot">{"".join(cols)}</div>'
        "</div></div>"
    )
