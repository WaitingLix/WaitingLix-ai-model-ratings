#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""scatter.py — 总分 vs 每任务成本 / 输出 token / 耗时 的散点图

三个图共用一个坐标系，切换标签换横轴。横轴用 log10 变换后的线性轴：视觉上是对数刻度，
但刻度、网格线、标注都在线性坐标里，避开 plotly 对数轴上 annotation / shape 的坐标换算坑。

本模块只负责「数据准备 + 页面片段」。数据来自 results.json 的 models[].usage 与 models[].score。

对外接口：
    TUNING            可调参数，页面 JS 只读这份配置
    CSS / JS          页面片段用的样式与脚本
    build_payload()   models -> 图表数据
    render()          models -> 卡片 HTML（含数据 script 标签）
"""
from __future__ import annotations

import html
import json
import math

# --------------------------------------------------------------------------- #
# 可调参数：改这里就够了，页面上的 JS 只读这份配置
# --------------------------------------------------------------------------- #
TUNING = {
    "chart_height": 520,
    # 圆点
    "dot": {
        "size": 16,            # 圆点直径（像素）
        "fill_alpha": 0.6,     # 填充不透明度；1 为实心
        "focus_pad": 4,        # 悬停时该点放大多少（像素）
        "overlap_push": True,  # 点重叠时是否自动错开
        "gap": 3,              # 错开后两个圆点之间留的空隙（像素）
        "min_contrast": 3,     # 圆点与卡片底色的最低对比度（WCAG 对图形对象的要求）
    },
    # 网格密度
    "grid": {
        # 横轴每个数量级里打标签 + 主网格线的倍数（对数轴）
        "x_major": [1, 2, 5],
        # 横轴每个数量级里只画次级网格线的倍数
        "x_minor": [1, 2, 3, 4, 5, 6, 7, 8, 9],
        "y_major": 5,          # 总分主网格线间隔；None 交给 plotly 自动
        "y_minor": 1,          # 总分次级网格线间隔；None 关闭次级网格
    },
    # 圆点里的编号
    "label": {
        "size": 9,             # 字号
        "dy": 0,               # 垂直微调（像素），正值向下
    },
    # 名称标注
    "name": {
        "size": 11,
        "near": 14,            # 候选位置的第一档距离（像素）
        "far": 26,             # 候选位置的第二档距离（像素），第三档为它的 1.7 倍
        "dist_cost": 2,        # 每远离 1 像素的代价，让没有冲突时优先贴紧圆点
        "frontier_bias": 200,  # 帕累托前沿上的点偏向左上角的代价（越大越偏向）
    },
    # 鼠标悬停提示框：底色取厂商色向卡片底色混合，文字始终不透明
    "hover": {
        "tint": 0.6,           # 厂商色向卡片底色混合的比例，越大越淡
        "alpha": 0.45,         # 底色不透明度，1 为完全不透明；调低才能明显透出图表内容
        "font_size": 12,
    },
    # 帕累托前沿线
    "pareto": {
        "width": 2,
        "dash": "dot",
    },
    # 图例
    "legend": {
        "col_min": 150,        # 每列最小宽度（像素），越小列越多越紧凑
    },
    "axis_pad": {"x": 0.07, "y": 0.12},   # 数据范围外的留白比例
}


def fmt_cost_tick(v: float) -> str:
    return f"${v:g}"


def fmt_tokens_tick(v: float) -> str:
    return f"{v / 10000:g}万"


def fmt_minutes_tick(v: float) -> str:
    return f"{v:g}"


def fmt_cost(v: float) -> str:
    return f"${v:.3f}" if v < 0.1 else f"${v:.2f}"


def fmt_tokens(v: float) -> str:
    return f"{v / 10000:.1f} 万"


def fmt_minutes(v: float) -> str:
    return f"{v:.1f} 分钟"


CHARTS = [
    {
        "id": "cost",
        "title": "总分 vs. 每任务成本",
        "axis": "每任务成本（美元，对数刻度）",
        "metric": "cost",
        "convert": lambda v: v,
        "tick_fmt": fmt_cost_tick,
        "fmt": fmt_cost,
        # 跨度两个数量级，默认的 [1,2,5] 够用
    },
    {
        "id": "tokens",
        "title": "总分 vs. 每任务输出 token",
        "axis": "每任务输出 token（对数刻度）",
        "metric": "tokens",
        "convert": lambda v: v,
        "tick_fmt": fmt_tokens_tick,
        "fmt": fmt_tokens,
        # 跨度不到一个数量级，默认倍数太疏，这里加密
        "x_major": [1, 1.5, 2, 3, 5, 7],
    },
    {
        "id": "time",
        "title": "总分 vs. 每任务耗时",
        "axis": "每任务耗时（分钟，对数刻度）",
        "metric": "seconds",
        "convert": lambda v: v / 60,
        "tick_fmt": fmt_minutes_tick,
        "fmt": fmt_minutes,
        "x_major": [1, 1.5, 2, 3, 5, 7],
    },
]


def pareto(points: list[dict]) -> list[dict]:
    """AA 的做法：按 x 升序，只保留 y 严格高于所有更便宜点的点。前沿只由真实评测结果算出。"""
    best: dict[float, dict] = {}
    for p in points:
        if p["virtual"]:
            continue
        cur = best.get(p["x"])
        if cur is None or p["y"] > cur["y"]:
            best[p["x"]] = p
    out, top = [], None
    for p in sorted(best.values(), key=lambda p: p["x"]):
        if top is None or p["y"] > top:
            out.append(p)
            top = p["y"]
    return out


def log_ticks(lo: float, hi: float, majors: list[float], minors: list[float]):
    """落在 [lo, hi] 内的主/次刻度值（原始量纲）。"""
    m, n = [], []
    for d in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi)) + 1):
        base = 10 ** d
        for mu in majors:
            v = base * mu
            if lo <= v <= hi:
                m.append(v)
        for mu in minors:
            v = base * mu
            if lo <= v <= hi and mu not in majors:
                n.append(v)
    return sorted(set(m)), sorted(set(n))


def _model_points(models: list[dict], metric: str) -> list[dict]:
    """挑出这一项有值的模型。取不到值的模型不画点。"""
    pts = []
    for m in models:
        u = m.get("usage") or {}
        v = u.get(metric)
        if not isinstance(v, (int, float)) or v <= 0:
            continue
        creator = m.get("creator") or {}
        pts.append(
            {
                "rank": m["rank"],
                "name": m.get("label") or m["name"],
                "creator": creator.get("name") or "",
                "color": creator.get("color") or "#888888",
                "virtual": bool(m.get("virtual")),
                "x": float(v),
                "y": float(m["score"]),
            }
        )
    return pts


def build_payload(models: list[dict]) -> dict:
    """models -> 页面 JS 要的图表数据。三个图各自只保留有值的模型。"""
    pad_x = TUNING["axis_pad"]["x"]
    pad_y = TUNING["axis_pad"]["y"]

    charts = []
    for c in CHARTS:
        pts = _model_points(models, c["metric"])
        if not pts:
            continue
        for p in pts:
            p["x"] = c["convert"](p["x"])
            p["lx"] = math.log10(p["x"])

        front = pareto(pts)
        front_ranks = {p["rank"] for p in front}
        for p in pts:
            p["frontier"] = p["rank"] in front_ranks

        lxs = [p["lx"] for p in pts]
        lmin, lmax = min(lxs), max(lxs)
        span = lmax - lmin or 1.0        # 只有一个点时给一个数量级的宽度
        lmin -= span * pad_x
        lmax += span * pad_x
        majors, minors = log_ticks(10 ** lmin, 10 ** lmax,
                                   c.get("x_major") or TUNING["grid"]["x_major"],
                                   TUNING["grid"]["x_minor"])

        ys = [p["y"] for p in pts]
        ymin, ymax = min(ys), max(ys)
        yspan = ymax - ymin or 1.0
        ymin -= yspan * pad_y
        ymax += yspan * pad_y

        charts.append(
            {
                "id": c["id"],
                "title": c["title"],
                "axis": c["axis"],
                "points": pts,
                "frontier": [{"lx": p["lx"], "y": p["y"]} for p in front],
                "xtext": [c["fmt"](p["x"]) for p in pts],
                "xrange": [lmin, lmax],
                "yrange": [ymin, ymax],
                "xticks": [[math.log10(v), c["tick_fmt"](v)] for v in majors],
                "xminor": [math.log10(v) for v in minors],
            }
        )

    return {"charts": charts, "tuning": TUNING}


CSS = """
.sc-controls{display:flex; gap:18px; align-items:center; flex-wrap:wrap; margin-bottom:16px; font-size:.86rem}
.sc-tabs{display:inline-flex; border:1px solid var(--line); border-radius:8px; overflow:hidden; background:var(--card)}
.sc-tabs button{border:0; border-right:1px solid var(--line); background:transparent; color:var(--muted);
  padding:6px 14px; font-size:.84rem; cursor:pointer; white-space:nowrap}
.sc-tabs button:last-child{border-right:0}
.sc-tabs button:hover{color:var(--ink)}
.sc-tabs button.on{background:var(--chipbg); color:var(--ink); font-weight:600}
.sc-ctl{display:inline-flex; align-items:center; gap:8px; color:var(--muted)}
.sc-chk{display:inline-flex; align-items:center; gap:6px; cursor:pointer; color:var(--muted)}
.sc-legend{display:grid; gap:3px 10px; margin-top:12px}
.sc-lg{display:flex; align-items:center; gap:6px; font-size:.76rem; cursor:default;
  border-radius:6px; padding:1px 4px; margin:0 -4px}
.sc-lg:hover{background:var(--hover)}
.sc-pin{flex:0 0 auto; width:16px; height:16px; border-radius:50%; display:grid; place-items:center;
  font-size:.6rem; font-weight:700; font-variant-numeric:tabular-nums}
.sc-chart{width:100%; position:relative}
.sc-tip{position:absolute; display:none; pointer-events:none; z-index:30;
  padding:8px 11px; border-radius:7px; border:1px solid; white-space:nowrap;
  font-size:12px; line-height:1.6; color:var(--ink)}
.sc-tip b{font-size:12.5px}
"""


JS = r"""
(function(){
  var el = document.getElementById('sc-data');
  if(!el) return;
  var D = JSON.parse(el.textContent);
  var T = D.tuning;
  var charts = D.charts, byId = {};
  charts.forEach(function(c){ byId[c.id] = c; });
  var active = charts[0].id, mode = 'rank', showPareto = true, focusRank = null;
  try {
    var q = new URLSearchParams(location.search);
    if(q.get('tab') && byId[q.get('tab')]) active = q.get('tab');
    if(q.get('mode') === 'name') mode = 'name';
    if(q.get('pareto') === '0') showPareto = false;
  } catch(e) {}

  var chartEl = document.getElementById('sc-chart');
  var tipEl = document.createElement('div');
  tipEl.className = 'sc-tip';
  chartEl.appendChild(tipEl);

  // 颜色统一解析成 [r,g,b]：十六进制、rgb()/rgba() 字符串、数组都能吃。
  function parseColor(c){
    if(Array.isArray(c)) return c;
    var s = String(c === undefined || c === null ? '#888' : c).trim();
    var m = s.match(/^rgba?\(([^)]+)\)$/);
    if(m) return m[1].split(',').slice(0,3).map(function(v){ return parseFloat(v); });
    var h = s.replace('#','');
    if(h.length===3){ h = h[0]+h[0]+h[1]+h[1]+h[2]+h[2]; }
    return [parseInt(h.substr(0,2),16), parseInt(h.substr(2,2),16), parseInt(h.substr(4,2),16)];
  }
  function rgba(c, alpha){
    return 'rgba(' + parseColor(c).map(Math.round).join(',') + ',' + alpha + ')';
  }
  function mix(c, k, base){
    var a = parseColor(c), b = parseColor(base);
    return a.map(function(v,i){ return Math.round(v + (b[i]-v)*k); });
  }
  function lumOf(a){ return (0.299*a[0] + 0.587*a[1] + 0.114*a[2]) / 255; }

  // 主题色每次绘制现读，深浅色切换后重绘即可跟随
  var INK, MUTED, LINE, LINE2, CARD;
  function readTheme(){
    var cs = getComputedStyle(document.documentElement);
    INK = cs.getPropertyValue('--ink').trim() || '#141a22';
    MUTED = cs.getPropertyValue('--muted').trim() || '#5f6b7a';
    LINE = cs.getPropertyValue('--line').trim() || '#e4e8ee';
    LINE2 = cs.getPropertyValue('--line2').trim() || '#eef1f5';
    CARD = cs.getPropertyValue('--card').trim() || '#ffffff';
  }
  // 圆点是半透明的，编号要按"叠在卡片底色上之后的颜色"挑黑字还是白字
  function inkOnFill(c){
    return lumOf(mix(c, 1 - T.dot.fill_alpha, CARD)) > 0.62 ? INK : '#ffffff';
  }

  // WCAG 的相对亮度与对比度
  function relLum(a){
    var c = a.map(function(v){
      v = v / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contrast(a, b){
    var la = relLum(a), lb = relLum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  }
  // 圆点按不透明度叠在卡片底色上之后，实际看到的颜色
  function onCard(c){ return mix(c, 1 - T.dot.fill_alpha, CARD); }
  // 厂商色与卡片底色的对比度不足 T.dot.min_contrast 时，朝背景的反方向调整：
  // 深色底提亮、浅色底压暗。判断只看对比度，两种主题同一套规则。
  function dotColor(c){
    var base = parseColor(c), card = parseColor(CARD);
    if(contrast(onCard(base), card) >= T.dot.min_contrast) return base;
    var target = lumOf(card) > 0.5 ? [0, 0, 0] : [255, 255, 255];
    var out = base;
    for(var k = 0.02; k <= 1.0001; k += 0.02){
      out = mix(base, k, target);
      if(contrast(onCard(out), card) >= T.dot.min_contrast) break;
    }
    return out;
  }

  // 重叠错开：把像素距离小于圆点直径的点对沿连线方向对称推开
  function relax(pos, DD){
    for(var it=0; it<12; it++){
      var moved = false;
      for(var i=0;i<pos.length;i++){
        for(var j=i+1;j<pos.length;j++){
          var dx = pos[j].x - pos[i].x, dy = pos[j].y - pos[i].y;
          var d = Math.sqrt(dx*dx + dy*dy);
          if(d >= DD) continue;
          if(d < 0.5){ dx = 1; dy = 0; d = 1; }      // 几乎完全重合：默认沿水平方向分开
          var push = (DD - d) / 2, ux = dx/d, uy = dy/d;
          pos[i].x -= ux*push; pos[i].y -= uy*push;
          pos[j].x += ux*push; pos[j].y += uy*push;
          moved = true;
        }
      }
      if(!moved) break;
    }
  }

  // 一个标签框与所有障碍物的重叠代价（按障碍物种类加权）
  function boxCost(box, obstacles){
    var cost = 0;
    obstacles.forEach(function(o){
      var ox0 = o.x0 !== undefined ? o.x0 : o.x - o.w/2;
      var oy0 = o.y0 !== undefined ? o.y0 : o.y - o.h/2;
      var ox1 = o.x1 !== undefined ? o.x1 : o.x + o.w/2;
      var oy1 = o.y1 !== undefined ? o.y1 : o.y + o.h/2;
      var iw = Math.min(box.x1, ox1) - Math.max(box.x0, ox0);
      var ih = Math.min(box.y1, oy1) - Math.max(box.y0, oy0);
      if(iw > 0 && ih > 0) cost += iw * ih * (o.k || 1);
    });
    return cost;
  }

  function candidateDirs(){
    var dirs = [[1,0],[-1,0],[0,-1],[0,1],[1,-1],[-1,-1],[1,1],[-1,1]];
    var out = [];
    dirs.forEach(function(d){
      [T.name.near, T.name.far, T.name.far * 1.7].forEach(function(dist){
        out.push({dx:d[0]*dist, dy:d[1]*dist});
      });
    });
    return out;
  }

  // 某个候选位置的总代价：重叠 + 出界 + 离点太远 + 前沿点没放左上角
  function labelCost(it, c, obstacles, pw, ph){
    var w = it.lw, h = it.lh;
    var x0 = c.dx > 0 ? it.x + c.dx : (c.dx < 0 ? it.x + c.dx - w : it.x - w/2);
    var y0 = c.dy < 0 ? it.y + c.dy - h : (c.dy > 0 ? it.y + c.dy : it.y - h/2);
    var box = {x0:x0, y0:y0, x1:x0+w, y1:y0+h, k:3};
    var cost = boxCost(box, obstacles);
    if(box.x0 < 0 || box.x1 > pw || box.y0 < 0 || box.y1 > ph) cost += 4000;
    cost += Math.sqrt(c.dx*c.dx + c.dy*c.dy) * T.name.dist_cost;
    // 帕累托前沿上的点：左上角既没有别的点也没有前沿线，优先放那儿
    if(it.frontier && !(c.dx < 0 && c.dy < 0)) cost += T.name.frontier_bias;
    return {box:box, cost:cost};
  }

  // 名称标注的贪心避让 + 精修。
  // 障碍物：圆点、已放好的标签、帕累托前沿线（按像素采样）。
  // 前沿点先放：它们的左上角是天然空位，先占住；其余点再填。
  function placeLabels(items, pw, ph, obstacles){
    var fixed = obstacles.concat(items.map(function(it){
      return {x:it.x, y:it.y, w:T.dot.size, h:T.dot.size, k:1};
    }));
    items.forEach(function(it){
      it.lw = it.name.length * (T.name.size * 0.62) + 10;   // 宽度估得宽一点，宁可多留空
      it.lh = T.name.size + 5;
    });
    var order = items.slice().sort(function(a,b){
      if(a.frontier !== b.frontier) return a.frontier ? -1 : 1;
      return a.y - b.y;
    });
    var cands = candidateDirs();
    var placed = {}, out = {};

    function best(it, others){
      var b = null;
      cands.forEach(function(c){
        var r = labelCost(it, c, others, pw, ph);
        if(!b || r.cost < b.cost) b = {box:r.box, cost:r.cost, c:c};
      });
      return b;
    }
    function othersOf(rank){
      return fixed.concat(Object.keys(placed).filter(function(r){
        return +r !== rank;
      }).map(function(r){ return placed[r]; }));
    }

    order.forEach(function(it){
      var b = best(it, fixed.concat(Object.keys(placed).map(function(r){ return placed[r]; })));
      placed[it.rank] = b.box; out[it.rank] = b.c;
    });
    // 精修：前面的标签可能挡了后面的好位置，逐个重挑一遍
    for(var pass=0; pass<3; pass++){
      var improved = false;
      order.forEach(function(it){
        var others = othersOf(it.rank);
        var b = best(it, others);
        var cur = labelCost(it, out[it.rank], others, pw, ph).cost;
        if(b.cost < cur - 1){
          placed[it.rank] = b.box; out[it.rank] = b.c; improved = true;
        }
      });
      if(!improved) break;
    }
    return out;
  }

  // 帕累托前沿线按像素采样成小方块，当作标签的障碍物
  function lineObstacles(frontier, xmin, xmax, ymin, ymax, pw, ph){
    var out = [];
    function px(lx){ return (lx - xmin) / (xmax - xmin) * pw; }
    function py(y){ return (ymax - y) / (ymax - ymin) * ph; }
    for(var i=0;i+1<frontier.length;i++){
      var a = frontier[i], b = frontier[i+1];
      var ax = px(a.lx), ay = py(a.y), bx = px(b.lx), by = py(b.y);
      var len = Math.sqrt((bx-ax)*(bx-ax) + (by-ay)*(by-ay));
      var n = Math.max(2, Math.ceil(len / 8));
      for(var k=0;k<=n;k++){
        var t = k/n;
        out.push({x:ax + (bx-ax)*t, y:ay + (by-ay)*t, w:6, h:6, k:3});
      }
    }
    return out;
  }

  var state = {pos:null, annos:null, hl:null, dotBase:0, c:null, pad:null, w:0, h:0};

  // 自己画的提示框：背景透明度完全由 CSS 的 rgba 决定，不依赖 plotly 的 hoverlabel
  function showTip(q){
    var c = state.c, p = q.p;
    tipEl.innerHTML = '<b>' + p.name + '</b><br>厂商：' + p.creator
      + '<br>总分：' + p.y.toFixed(2)
      + '<br>' + c.axis.split('（')[0] + '：' + c.xtext[q.i]
      + (p.virtual ? '<br>虚拟对照条目' : '');
    tipEl.style.background = rgba(mix(q.color, T.hover.tint, CARD), T.hover.alpha);
    tipEl.style.borderColor = rgba(q.color, 0.45);
    tipEl.style.color = INK;
    tipEl.style.fontSize = T.hover.font_size + 'px';
    tipEl.style.display = 'block';
    var tw = tipEl.offsetWidth, th = tipEl.offsetHeight;
    var left = state.pad.l + q.x + 16, top = state.pad.t + q.y - th / 2;
    if(left + tw > state.w - 4) left = state.pad.l + q.x - 16 - tw;   // 右边放不下就翻到左边
    if(left < 4) left = 4;
    if(top < 4) top = 4;
    if(top + th > state.h - 4) top = state.h - 4 - th;
    tipEl.style.left = left + 'px';
    tipEl.style.top = top + 'px';
  }
  function hideTip(){ tipEl.style.display = 'none'; }

  function draw(){
    readTheme();
    var c = byId[active];
    var W = chartEl.clientWidth || 900, H = T.chart_height;
    var pad = {l:58, r:20, t:16, b:52};
    var pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
    var pts = c.points;
    var xmin = c.xrange[0], xmax = c.xrange[1], ymin = c.yrange[0], ymax = c.yrange[1];

    // 像素坐标 -> 重叠错开 -> 换算回数据坐标
    var pos = pts.map(function(p){
      var x = (p.lx - xmin) / (xmax - xmin) * pw, y = (ymax - p.y) / (ymax - ymin) * ph;
      return {p:p, x:x, y:y, tx:x, ty:y, name:p.name, rank:p.rank,
              frontier:p.frontier, i:pts.indexOf(p), color:dotColor(p.color)};
    });
    if(T.dot.overlap_push) relax(pos, T.dot.size + T.dot.gap);
    pos.forEach(function(q){
      q.ox = (q.x - q.tx) / pw * (xmax - xmin);
      q.oy = -(q.y - q.ty) / ph * (ymax - ymin);
      q.dx = q.p.lx + q.ox;
      q.dy = q.p.y + q.oy;
    });

    var shapes = c.xminor.map(function(lx){
      return {type:'line', xref:'x', yref:'paper', x0:lx, x1:lx, y0:0, y1:1,
              line:{color:LINE2, width:1}, layer:'below'};
    });

    var traces = [];
    if(showPareto && c.frontier.length > 1){
      traces.push({
        type:'scatter', mode:'lines',
        x:c.frontier.map(function(p){return p.lx;}), y:c.frontier.map(function(p){return p.y;}),
        line:{color:MUTED, width:T.pareto.width, dash:T.pareto.dash},
        hoverinfo:'skip', showlegend:false
      });
    }
    var dotBase = traces.length;
    // 每个点一条 trace：层级各自独立。提示框自己画浮层，不走 plotly 的 hoverlabel
    // ——它的背景透明度在不同环境下表现不一致。
    pos.forEach(function(q){
      var p = q.p;
      traces.push({
        type:'scatter', mode:'markers', name:p.name,
        x:[q.dx], y:[q.dy],
        marker:{size:T.dot.size, color:rgba(q.color, T.dot.fill_alpha),
                line:{width:1.5, color:CARD}},
        hoverinfo:'none',
        showlegend:false
      });
    });
    // 置顶用的高亮层：悬停时把该点搬到这里，画成实心
    var hl = traces.length;
    traces.push({
      type:'scatter', mode:'markers', x:[null], y:[null],
      marker:{size:T.dot.size + T.dot.focus_pad, color:CARD, line:{width:2, color:INK}},
      hoverinfo:'skip', showlegend:false
    });

    var annos;
    if(mode === 'rank'){
      annos = pos.map(function(q){
        return {
          x:q.dx, y:q.dy, xref:'x', yref:'y', text:String(q.rank), showarrow:false,
          xanchor:'center', yanchor:'middle', yshift:-T.label.dy,   // 像素模型向下为正，plotly 的 yshift 向上为正
          font:{size:T.label.size, color:inkOnFill(q.color)}
        };
      });
    } else {
      var obstacles = showPareto ? lineObstacles(c.frontier, xmin, xmax, ymin, ymax, pw, ph) : [];
      var place = placeLabels(pos, pw, ph, obstacles);
      annos = pos.map(function(q){
        var c2 = place[q.rank];
        return {
          x:q.dx, y:q.dy, xref:'x', yref:'y', text:q.name, showarrow:false,
          xanchor:c2.dx > 0 ? 'left' : (c2.dx < 0 ? 'right' : 'center'),
          yanchor:c2.dy < 0 ? 'bottom' : (c2.dy > 0 ? 'top' : 'middle'),
          xshift:c2.dx, yshift:-c2.dy,      // 像素模型向下为正，plotly 的 yshift 向上为正
          font:{size:T.name.size, color:MUTED}
        };
      });
    }

    var yaxis = {range:[ymin, ymax], gridcolor:LINE, linecolor:LINE, zeroline:false,
                 title:{text:'总分（0–100）', font:{size:11}, standoff:6}};
    if(T.grid.y_major) yaxis.dtick = T.grid.y_major;
    if(T.grid.y_minor) yaxis.minor = {dtick:T.grid.y_minor, showgrid:true, gridcolor:LINE2};

    var layout = {
      paper_bgcolor:'rgba(0,0,0,0)', plot_bgcolor:'rgba(0,0,0,0)',
      font:{family:'-apple-system,"PingFang SC","Microsoft YaHei",sans-serif', size:12, color:MUTED},
      margin:pad, height:H, showlegend:false, shapes:shapes, annotations:annos,
      hovermode:'closest',
      xaxis:{
        range:[xmin, xmax], gridcolor:LINE, linecolor:LINE, zeroline:false,
        tickvals:c.xticks.map(function(t){return t[0];}),
        ticktext:c.xticks.map(function(t){return t[1];}),
        title:{text:c.axis, font:{size:11}, standoff:8}
      },
      yaxis:yaxis
    };
    Plotly.react('sc-chart', traces, layout, {displayModeBar:false, responsive:true, displaylogo:false});

    state.pos = pos; state.annos = annos; state.hl = hl; state.dotBase = dotBase;
    state.c = c; state.pad = pad; state.w = W; state.h = H;
    focus(focusRank);
    renderLegend(c);
  }

  // 把某个点提到最前：实心高亮层压住它，编号标注挪到数组末尾（标注按顺序叠放）
  function focus(rank){
    focusRank = rank;
    if(!state.pos) return;
    var q = null;
    if(rank !== null){
      state.pos.forEach(function(o){ if(o.rank === rank) q = o; });
    }
    if(q){
      Plotly.restyle('sc-chart', {
        x:[[q.dx]], y:[[q.dy]],
        'marker.color':[[rgba(q.color, 1)]],
        'marker.line.color':[[INK]]
      }, [state.hl]);
    } else {
      Plotly.restyle('sc-chart', {x:[[null]], y:[[null]]}, [state.hl]);
    }
    if(mode === 'rank' && state.annos){
      var rest = state.annos.filter(function(a, i){ return state.pos[i].rank !== rank; });
      var mine = state.annos.filter(function(a, i){ return state.pos[i].rank === rank; });
      Plotly.relayout('sc-chart', {annotations: rest.concat(mine)});
    }
  }

  // 顶部标签
  var tabs = document.getElementById('sc-tabs');
  charts.forEach(function(c){
    var b = document.createElement('button');
    b.textContent = c.title; b.dataset.id = c.id;
    b.className = c.id === active ? 'on' : '';
    b.addEventListener('click', function(){
      active = c.id;
      Array.prototype.forEach.call(tabs.children, function(x){
        x.classList.toggle('on', x.dataset.id === active);
      });
      draw();
    });
    tabs.appendChild(b);
  });

  // 标注方式
  var modeBox = document.getElementById('sc-mode');
  Array.prototype.forEach.call(modeBox.children, function(b){
    b.classList.toggle('on', b.dataset.mode === mode);
    b.addEventListener('click', function(){
      mode = b.dataset.mode;
      Array.prototype.forEach.call(modeBox.children, function(x){
        x.classList.toggle('on', x.dataset.mode === mode);
      });
      draw();
    });
  });

  // 编号对照表：鼠标移上去等于"选中查看这个模型"，把它提到最前。
  // 按当前图里实际有值的模型重建：某一项取不到值的模型不该出现在这一项的对照表里。
  var lg = document.getElementById('sc-legend');
  lg.style.gridTemplateColumns = 'repeat(auto-fill,minmax(' + T.legend.col_min + 'px,1fr))';
  function renderLegend(c){
    lg.textContent = '';
    c.points.forEach(function(m){
      var d = document.createElement('div'); d.className = 'sc-lg';
      var pin = document.createElement('span'); pin.className = 'sc-pin';
      var col = dotColor(m.color);
      pin.style.background = rgba(col, T.dot.fill_alpha);
      pin.style.color = inkOnFill(col);
      pin.textContent = m.rank;
      var nm = document.createElement('span'); nm.textContent = m.name;
      d.appendChild(pin); d.appendChild(nm); lg.appendChild(d);
      d.addEventListener('mouseenter', function(){
        focus(m.rank);
        state.pos.forEach(function(q){ if(q.rank === m.rank) showTip(q); });
      });
      d.addEventListener('mouseleave', function(){ focus(null); hideTip(); });
    });
  }

  var paretoBox = document.getElementById('sc-pareto');
  paretoBox.checked = showPareto;
  paretoBox.addEventListener('change', function(e){
    showPareto = e.target.checked; draw();
  });

  draw();

  // 事件要在首次绘图之后绑：plotly 是在第一次 newPlot 时才给元素挂上 on()
  chartEl.on('plotly_hover', function(ev){
    if(!ev.points || !ev.points.length) return;
    var pt = ev.points[0];
    var q = state.pos && state.pos[pt.curveNumber - state.dotBase];
    if(q){ focus(q.rank); showTip(q); }
  });
  chartEl.on('plotly_unhover', function(){ focus(null); hideTip(); });

  // 主题切换由 exporter 的主题按钮派发事件，这里跟着重绘
  window.addEventListener('amr-theme', function(){ draw(); });

  var rt; window.addEventListener('resize', function(){ clearTimeout(rt); rt = setTimeout(draw, 180); });
})();
"""


def render(models: list[dict], note: str = "") -> str:
    """生成卡片 HTML（含图表数据）。三项数据都取不到时只给一句说明，不放图表。"""
    payload = build_payload(models)
    note_html = f'<p class="note">{html.escape(note)}</p>' if note else ""
    if not payload["charts"]:
        return note_html

    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return (
        '<div class="sc-controls">'
        '<span class="sc-tabs" id="sc-tabs"></span>'
        '<span class="sc-ctl">标注<span class="sc-tabs" id="sc-mode">'
        '<button data-mode="rank" class="on">编号</button><button data-mode="name">名称</button>'
        "</span></span>"
        '<label class="sc-chk"><input type="checkbox" id="sc-pareto" checked> 帕累托前沿线</label>'
        "</div>"
        '<div class="sc-chart" id="sc-chart"></div>'
        '<div class="sc-legend" id="sc-legend"></div>'
        + note_html
        + f'<script type="application/json" id="sc-data">{data}</script>'
    )
