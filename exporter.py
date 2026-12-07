#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
exporter.py — 把当前评分结果导出为单文件静态网页

    python exporter.py          # 生成 「标题.html」（与脚本同目录）
    python exporter.py -o out.html
    python exporter.py --no-inline   # 不内联 plotly.js，改用 CDN

特点:
  * 单文件自包含：plotly.js 内联，双击即可离线打开
  * 可勾选模型与维度，图表实时重绘（纯前端 JS，无需服务）
  * 深色 / 浅色主题切换，偏好记忆在 localStorage，首屏跟随系统
  * 页头与页脚标注「数据更新时间 / 导出时间」，页脚附评测版本
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import datetime
from pathlib import Path

from plotly.offline import get_plotlyjs, get_plotlyjs_version

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import bench  # noqa: E402
import content  # noqa: E402
import table  # noqa: E402

RESULTS_PATH = ROOT / "data" / "results.json"
OUTPUT_NAME = f"{content.TITLE}.html"          # 直接放在根目录，文件名即标题
DEFAULT_OUT = ROOT / OUTPUT_NAME

DIMS = tuple(s.key for s in bench.SLOTS)
SHORT = {s.key: s.label for s in bench.ALL_SLOTS}

CSS = """
:root{
  --bg:#f6f7f9; --card:#ffffff; --ink:#141a22; --muted:#5f6b7a;
  --line:#e4e8ee; --line2:#d8dee7; --accent:#2f6fed; --soft:#eef3fe;
  --hover:#f7f9fc; --track:#e9edf3; --miss:#c0392b;
  --virtual:#6d3fc4; --virtual-bg:#f4f0fc;
  --warnbg:#fff7ed; --warnink:#7c2d12; --warn:#b45309;
  --chip:#ffffff; --chipbg:#f1f4f9; --logo-plate:transparent;
}
html[data-theme="dark"]{
  --bg:#0b0f16; --card:#131a25; --ink:#e8ecf3; --muted:#8b98ac;
  --line:#232c3b; --line2:#2c374a; --accent:#4f8cff; --soft:#16233a;
  --hover:#182031; --track:#243040; --miss:#ff6b6b;
  --virtual:#b79cff; --virtual-bg:#1e1a33;
  --warnbg:#2a1c12; --warnink:#f3c9a6; --warn:#f59e0b;
  --chip:#182131; --chipbg:#1b2434; --logo-plate:#f2f4f8;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{
  margin:0; background:var(--bg); color:var(--ink);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  line-height:1.75; font-size:15px; transition:background .2s ease,color .2s ease;
}
.wrap{max-width:1180px; margin:0 auto; padding:44px 24px 64px}
.head{display:flex; justify-content:space-between; align-items:flex-start; gap:18px; margin-bottom:26px}
h1{font-size:2rem; line-height:1.3; margin:0 0 8px; letter-spacing:-.02em}
.sub{color:var(--muted); font-size:.92rem; margin:0}
.stamp{
  display:inline-flex; align-items:center; gap:8px; margin-top:14px;
  background:var(--soft); color:var(--accent); border:1px solid var(--line2);
  padding:5px 12px; border-radius:999px; font-size:.82rem; font-variant-numeric:tabular-nums;
}
.dot{width:6px; height:6px; border-radius:50%; background:var(--accent)}
.theme-btn{
  flex:0 0 auto; width:40px; height:40px; border-radius:10px; cursor:pointer;
  border:1px solid var(--line); background:var(--card); color:var(--ink);
  font-size:1rem; line-height:1; display:grid; place-items:center;
}
.theme-btn:hover{border-color:var(--accent)}
.card{background:var(--card); border:1px solid var(--line); border-radius:14px; padding:24px 26px; margin-bottom:22px}
.card h2{font-size:1.06rem; margin:0 0 16px; letter-spacing:.01em; display:flex; align-items:baseline; gap:10px; flex-wrap:wrap}
.h2-sub{font-size:.78rem; font-weight:400; color:var(--muted)}
.intro p{margin:0 0 14px; font-size:.94rem; color:var(--ink)}
.intro .intro-lead{font-size:.98rem}
.intro ol{margin:0 0 14px; padding-left:1.35em}
.intro li{margin-bottom:10px; font-size:.94rem}
.intro .intro-closing{border-top:1px dashed var(--line); padding-top:14px; margin-bottom:0}
.pickers{display:grid; grid-template-columns:1fr; gap:14px; margin-bottom:18px}
.pick-t{font-size:.76rem; color:var(--muted); letter-spacing:.04em; margin-bottom:7px}
.chips{display:flex; flex-wrap:wrap; gap:8px}
.chip{
  display:inline-flex; align-items:center; gap:7px; padding:5px 11px;
  border:1px solid var(--line); border-radius:999px; background:var(--chip);
  cursor:pointer; font-size:.82rem; user-select:none; transition:border-color .15s,background .15s;
}
.chip:hover{border-color:var(--accent)}
.chip input{accent-color:var(--accent); margin:0; cursor:pointer}
.chip.on{border-color:var(--accent); background:var(--soft); color:var(--accent)}
.viewtabs{display:flex; gap:8px; align-items:center; margin:2px 0 8px; flex-wrap:wrap}
.viewtab{
  border:1px solid var(--line); background:var(--chip); color:var(--muted);
  padding:5px 13px; border-radius:8px; font-size:.82rem; cursor:pointer;
}
.viewtab.on{background:var(--accent); border-color:var(--accent); color:#fff}
.viz-hint{font-size:.78rem; color:var(--miss); display:none}
.note{font-size:.82rem; color:var(--muted); margin-top:10px}
.scroll-hint{display:none; font-size:.75rem; color:var(--muted); margin:8px 0 0; letter-spacing:.02em}
.banner{border-left:3px solid var(--warn); background:var(--warnbg); color:var(--warnink); padding:10px 14px; border-radius:8px; font-size:.86rem; margin-bottom:18px}
footer{color:var(--muted); font-size:.8rem; border-top:1px solid var(--line); padding-top:18px; margin-top:8px; line-height:1.9}
footer a{color:var(--accent)}
code{background:var(--chipbg); padding:1px 5px; border-radius:4px; font-size:.85em}
@media (max-width:640px){
  .wrap{padding:24px 14px 40px}
  h1{font-size:1.45rem; line-height:1.35}
  .sub{font-size:.85rem}
  .head{gap:12px; margin-bottom:20px}
  .theme-btn{width:36px; height:36px}
  .stamp{font-size:.76rem; padding:4px 10px; margin-top:10px}
  .card{padding:16px 14px; border-radius:12px; margin-bottom:16px}
  .card h2{font-size:1rem; margin-bottom:12px}
  .h2-sub{flex-basis:100%; margin-top:2px}
  .intro p,.intro li{font-size:.92rem; line-height:1.95}
  .intro .intro-lead{font-size:.95rem}
  .chips{gap:7px}
  .chip{padding:6px 10px; font-size:.8rem}
  .viewtab{padding:7px 14px; font-size:.82rem}
  .note{font-size:.78rem}
  footer{font-size:.76rem}

  /* 表格保留横向滚动，模型名冻结在左侧 */
  .rt-scroll{
    overflow-x:auto; -webkit-overflow-scrolling:touch;
    margin:0 -14px; padding:0 14px;
  }
  .rtable{min-width:640px; font-size:.78rem}
  .rtable th,.rtable td{padding:8px 7px}
  .rtable th{font-size:.68rem}
  .rtable td.c-name{
    position:sticky; left:0; z-index:2; background:var(--card);
    box-shadow:10px 0 10px -10px rgba(0,0,0,.45);
    padding-left:10px;
  }
  .rtable tbody tr:hover td.c-name{background:var(--hover)}
  .rtable td.rt-score b{font-size:.92rem; margin-right:6px}
  .rt-bar{width:44px}
  .rt-logo{width:13px; height:13px; vertical-align:-2px; margin-right:5px}
  .scroll-hint{display:block}
}
@media print{
  body{background:#fff; color:#000} .card{break-inside:avoid} .theme-btn,.viewtabs{display:none}
}
"""

CHART_JS = r"""
(function(){
  var RAW = JSON.parse(document.getElementById('viz-data').textContent);
  var MODELS = RAW.models || [], DIMS = RAW.dims || [];
  var LABEL = {}; DIMS.forEach(function(d){ LABEL[d.key] = d.label; });
  var PALETTE = ["#2f6fed","#ef6c4d","#12a37a","#d9a521","#7c5cd6","#d2618f","#0f9bb5"];
  var MAXPICK = 8;
  var selM = {}, selD = {}, ORDER = MODELS.map(function(m){ return m.name; });
  MODELS.slice(0,5).forEach(function(m){ selM[m.name] = true; });
  DIMS.forEach(function(d){ selD[d.key] = true; });

  var mBox = document.getElementById('m-pick');
  var dBox = document.getElementById('d-pick');
  var hint = document.getElementById('viz-hint');
  var CFG = {displayModeBar:false, responsive:true, displaylogo:false};

  function v(name){ return getComputedStyle(document.body).getPropertyValue(name).trim() || '#888'; }
  function hexa(hex, a){
    var h = hex.replace('#','');
    return 'rgba('+parseInt(h.substr(0,2),16)+','+parseInt(h.substr(2,2),16)+','+parseInt(h.substr(4,2),16)+','+a+')';
  }
  function picked(){ return ORDER.filter(function(n){ return selM[n]; }); }
  function dims(){ return DIMS.map(function(d){ return d.key; }).filter(function(k){ return selD[k]; }); }

  function chip(text, on, cb){
    var lab = document.createElement('label');
    lab.className = 'chip' + (on ? ' on' : '');
    var inp = document.createElement('input');
    inp.type = 'checkbox'; inp.checked = on;
    var sp = document.createElement('span'); sp.textContent = text;
    lab.appendChild(inp); lab.appendChild(sp);
    inp.addEventListener('change', function(){
      lab.classList.toggle('on', inp.checked);
      cb(inp.checked, inp);
    });
    return lab;
  }

  MODELS.forEach(function(m){
    mBox.appendChild(chip(m.name, !!selM[m.name], function(on, inp){
      if(on){
        if(Object.keys(selM).length >= MAXPICK){
          inp.checked = false; inp.parentNode.classList.remove('on');
          hint.textContent = '最多同时对比 ' + MAXPICK + ' 个模型';
          hint.style.display = 'block';
          return;
        }
        selM[m.name] = true;
      } else { delete selM[m.name]; }
      hint.style.display = 'none';
      draw();
    }));
  });
  DIMS.forEach(function(d){
    dBox.appendChild(chip(d.label, true, function(on){
      if(on) selD[d.key] = true; else delete selD[d.key];
      draw();
    }));
  });

  function chartH(){ return window.innerWidth < 640 ? 330 : 440; }
  function isPhone(){ return window.innerWidth < 640; }

  function radarLayout(){
    return {
      paper_bgcolor:'rgba(0,0,0,0)', plot_bgcolor:'rgba(0,0,0,0)',
      font:{family:'-apple-system,"PingFang SC","Microsoft YaHei",sans-serif', size:12, color:v('--muted')},
      polar:{
        bgcolor:'rgba(0,0,0,0)',
        radialaxis:{range:[0,100], showline:false, gridcolor:v('--line'),
                    tickfont:{size:isPhone()?8:10, color:v('--muted')}},
        angularaxis:{gridcolor:v('--line'), tickfont:{size:isPhone()?9:11, color:v('--ink')}}
      },
      legend:{orientation:'h', y:-0.16, x:0.5, xanchor:'center', font:{size:isPhone()?9:11, color:v('--muted')}},
      margin:isPhone()?{l:32,r:32,t:26,b:14}:{l:44,r:44,t:16,b:20},
      height:chartH(), showlegend:true
    };
  }
  function barLayout(){
    return {
      paper_bgcolor:'rgba(0,0,0,0)', plot_bgcolor:'rgba(0,0,0,0)',
      font:{family:'-apple-system,"PingFang SC","Microsoft YaHei",sans-serif', size:12, color:v('--muted')},
      barmode:'group', bargap:0.28, bargroupgap:0.08,
      yaxis:{range:[0,100], gridcolor:v('--line'), color:v('--muted'), automargin:true,
             title:{text:'分值 (0–100)', font:{size:11}}},
      xaxis:{tickangle:isPhone()?-40:-22, automargin:true,
             tickfont:{size:isPhone()?9:11, color:v('--ink')}, color:v('--muted')},
      legend:{orientation:'h', y:1.14, x:0, font:{size:isPhone()?9:11, color:v('--muted')}},
      margin:{l:10,r:12,t:isPhone()?44:34,b:10}, height:chartH()
    };
  }

  function draw(){
    var ms = picked(), ds = dims();
    if(!ms.length || ds.length < 3){
      Plotly.purge('viz-radar'); Plotly.purge('viz-bar');
      hint.textContent = !ms.length ? '请至少选择 1 个模型' : '至少选择 3 个维度';
      hint.style.display = 'block';
      return;
    }
    hint.style.display = 'none';

    var byName = {}; MODELS.forEach(function(m){ byName[m.name] = m; });

    var rt = ms.map(function(n, i){
      var dm = byName[n].dims;
      var r = ds.map(function(k){ return dm[k]; });
      var th = ds.map(function(k){ return LABEL[k]; });
      var c = PALETTE[i % PALETTE.length];
      return {
        type:'scatterpolar', name:n, r:r.concat([r[0]]), theta:th.concat([th[0]]),
        fill:'toself', fillcolor:hexa(c, 0.10),
        line:{color:c, width:2.4}, marker:{size:4, color:c},
        hovertemplate:'%{theta}: %{r:.1f}<extra>' + n + '</extra>'
      };
    });
    Plotly.react('viz-radar', rt, radarLayout(), CFG);

    var bt = ds.map(function(k, i){
      return {
        type:'bar', name:LABEL[k], x:ms,
        y:ms.map(function(n){ return byName[n].dims[k]; }),
        marker:{color:PALETTE[i % PALETTE.length]},
        hovertemplate:'%{x}<br>' + LABEL[k] + ': %{y:.1f}<extra></extra>'
      };
    });
    Plotly.react('viz-bar', bt, barLayout(), CFG);
  }

  Array.prototype.forEach.call(document.querySelectorAll('.viewtab'), function(b){
    b.addEventListener('click', function(){
      Array.prototype.forEach.call(document.querySelectorAll('.viewtab'), function(x){ x.classList.remove('on'); });
      b.classList.add('on');
      var radar = document.getElementById('viz-radar'), bar = document.getElementById('viz-bar');
      var isRadar = b.dataset.view === 'radar';
      radar.style.display = isRadar ? 'block' : 'none';
      bar.style.display = isRadar ? 'none' : 'block';
      Plotly.Plots.resize(isRadar ? radar : bar);
    });
  });

  var btn = document.getElementById('theme-btn');
  function applyTheme(t){
    document.documentElement.dataset.theme = t;
    btn.textContent = t === 'dark' ? '☀' : '☾';
    btn.title = t === 'dark' ? '切换到浅色' : '切换到深色';
    try { localStorage.setItem('amr-theme', t); } catch(e) {}
    draw();
  }
  btn.addEventListener('click', function(){
    applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  });

  var saved = null;
  try { saved = localStorage.getItem('amr-theme'); } catch(e) {}
  var initTheme = saved || ((window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light');
  document.documentElement.dataset.theme = initTheme;
  btn.textContent = initTheme === 'dark' ? '☀' : '☾';
  btn.title = initTheme === 'dark' ? '切换到浅色' : '切换到深色';

  draw();

  var rt;
  window.addEventListener('resize', function(){
    clearTimeout(rt);
    rt = setTimeout(draw, 180);
  });
})();
"""


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def fmt_time(s: str | None) -> str:
    if not s:
        return "—"
    try:
        return datetime.fromisoformat(s).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return s


def build(out_path: Path | str | None = None, embed_js: bool = True) -> Path:
    """生成静态网页，返回输出路径。"""
    results = load_json(RESULTS_PATH)
    meta = results.get("meta", {})
    models = results.get("models", [])
    if not models:
        raise RuntimeError("results.json 里没有模型数据，请先运行 calculator.py")

    out = Path(out_path) if out_path else DEFAULT_OUT
    out.parent.mkdir(parents=True, exist_ok=True)

    data_time = fmt_time(meta.get("fetched_at"))
    build_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    viz = {
        "models": [
            {
                "name": m.get("label") or m["name"],
                "score": m["score"],
                "dims": {k: round(float(m["dims"][k]), 1) for k in list(DIMS) + ["Lang"]},
            }
            for m in models
        ],
        "dims": [{"key": k, "label": SHORT[k]} for k in list(DIMS) + ["Lang"]],
    }
    viz_json = json.dumps(viz, ensure_ascii=False).replace("</", "<\\/")

    if embed_js:
        plotly_tag = "<script>" + get_plotlyjs().replace("</script", "<\\/script") + "</script>"
    else:
        plotly_tag = (
            f'<script src="https://cdn.plot.ly/plotly-{get_plotlyjs_version()}.min.js" charset="utf-8"></script>'
        )

    banner = ""
    if meta.get("degraded"):
        banner = (
            f'<div class="banner">降级数据：本次未抓取成功，页面由 '
            f'{html.escape(str(meta.get("fetched_at", ""))[:16].replace("T", " "))} 的快照生成'
            f'（{html.escape(str(meta.get("degraded_reason", "原因未知")))}）。不代表当前状态。</div>'
        )

    miss = [m for m in models if m.get("partial")]
    miss_note = ""
    if miss:
        miss_note = (
            '<p class="note">⚠ '
            + "、".join(
                f'{html.escape(m.get("label") or m["name"])}（缺失 {html.escape("/".join(m["missing"]))}，按 0 计入）'
                for m in miss
            )
            + "。缺失项按 0 计入，该行总分随之为 0。</p>"
        )

    bv = meta.get("bench_versions") or {}
    ver_txt = ""
    if bv:
        parts = []
        if bv.get("index"):
            parts.append(f"Intelligence Index v{bv['index']}")
        for slot in bench.SLOTS:
            spec = bench.active(slot.key)
            ver = bv.get(spec.family)
            if spec.site_fmt and ver:
                parts.append(spec.site_fmt.format(v=ver))
        if parts:
            ver_txt = "评测版本：" + " / ".join(parts) + "<br>"

    refs = meta.get("elo_refs") or {}
    ref_sentence = ""
    if refs:
        label_of = {m.get("aa_slug"): (m.get("label") or m.get("name")) for m in models}
        items = []
        for key in ("Brief", "Literate", "Scannable"):
            slug = (refs.get(key) or {}).get("slug")
            if slug:
                items.append(f"{key} 对 {label_of.get(slug) or slug}")
        if items:
            ref_sentence = "参照：" + "、".join(items) + "。"

    page = f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{html.escape(content.TITLE)} · {data_time}</title>
<meta name="description" content="{html.escape(content.SUBTITLE)}">
<style>{table.CSS_LIGHT}{CSS}</style>
</head>
<body>
<div class="wrap">
  <header class="head">
    <div>
      <h1>{html.escape(content.TITLE)}</h1>
      <p class="sub">{html.escape(content.SUBTITLE)}</p>
      <div class="stamp"><span class="dot"></span>数据更新于 {data_time}　·　导出 {build_time}</div>
    </div>
    <button id="theme-btn" class="theme-btn" title="切换深色/浅色" aria-label="切换主题">☾</button>
  </header>

  <section class="card intro">
    <h2>关于这套评分</h2>
    {content.intro_html()}
  </section>

  {banner}

  <section class="card">
    <h2>综合排名</h2>
    {table.render(models)}
    <p class="scroll-hint">← 左右滑动查看全部维度 →</p>
    <p class="note">总分区间 0–100：各项先归一到 0–100，再取加权几何平均；FC 权重 0.40，其余各 0.15。
    Briefcase 与 Personality 原始值是 Elo，折算为“相对参照模型的胜率”（400 分差 = 10:1 胜算），故 50 表示与参照模型五五开。
    {ref_sentence}</p>
    {miss_note}
  </section>

  <section class="card">
    <h2>多维对比 <span class="h2-sub">勾选模型与维度，图表即时重绘</span></h2>
    <div class="pickers">
      <div>
        <div class="pick-t">模型（最多 8 个，默认前 5 名）</div>
        <div class="chips" id="m-pick"></div>
      </div>
      <div>
        <div class="pick-t">维度（至少 3 个）</div>
        <div class="chips" id="d-pick"></div>
      </div>
    </div>
    <div class="viewtabs">
      <button class="viewtab on" data-view="radar">雷达图</button>
      <button class="viewtab" data-view="bar">分组柱状</button>
      <span class="viz-hint" id="viz-hint"></span>
    </div>
    <div id="viz-radar"></div>
    <div id="viz-bar" style="display:none"></div>
    <p class="note">Lang = √(Literate × Scannable)。点击图例可单独隐藏某条；雷达半径 0–100。</p>
  </section>

  <footer>
    数据源：Artificial Analysis（<a href="https://artificialanalysis.ai">artificialanalysis.ai</a>），
    版权归其所有，本页仅为个人研究用途的二次加工。<br>
    评分公式：<code>Score = FC^0.40 × TB^0.15 × Auto^0.15 × Brief^0.15 × Lang^0.15</code><br>
    {ver_txt}数据更新 {data_time}　·　页面导出 {build_time}<br>
    图表库 Plotly.js（MIT）　·　数据 © Artificial Analysis　·　由 WaitingLi 生成
  </footer>
</div>
{plotly_tag}
<script type="application/json" id="viz-data">{viz_json}</script>
<script>{CHART_JS}</script>

<script type="text/plain" id="third-party-notices">
plotly.js - https://github.com/plotly/plotly.js
Copyright (c) 2012-2025 Plotly, Inc.
Released under the MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy, modify,
merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be included in all copies
or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE
OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
</script>
</body>
</html>
"""
    out.write_text(page, encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="导出静态评分网页")
    ap.add_argument("-o", "--output", help=f"输出路径，默认 ./{OUTPUT_NAME}")
    ap.add_argument("--no-inline", action="store_true", help="不内联 plotly.js（改用 CDN，文件更小但需联网）")
    args = ap.parse_args(argv)
    try:
        bench.validate()
    except bench.ConfigError as e:
        print(f"[配置错误] {e}")
        return 1
    path = build(args.output, embed_js=not args.no_inline)
    print(f"已导出: {path}  ({path.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
