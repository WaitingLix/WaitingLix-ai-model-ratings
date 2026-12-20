#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""palette.py — 厂商色在页面底色上的可读性规则（各图表共用）

页面上的图形一律使用厂商色。厂商色是为浅色底设计的，放到深色底上几乎看不见（OpenAI 的 #1f1f1f），
所以按对比度统一调整：图形叠到卡片底色上后，与底色的对比度低于 MIN_CONTRAST 时，
就朝与底色相反的方向调整（深色底提亮、浅色底压暗）。叠在彩色图形上的文字用 APCA 在黑字与白字中
挑感知对比度更高的那个。

对外接口：
    MIN_CONTRAST   图形与卡片底色的最低对比度（WCAG 对图形对象的要求）
    JS             页面片段用的脚本，定义 window.AMRPalette
"""
from __future__ import annotations

MIN_CONTRAST = 3

JS = r"""
(function(){
  var MIN_CONTRAST = %d;

  // 颜色统一解析成 [r,g,b]：十六进制、rgb()/rgba() 字符串、数组都接受。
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

  // 颜色 c 按不透明度 alpha 叠在底色 base 上之后，实际看到的颜色
  function over(c, alpha, base){ return mix(c, 1 - alpha, base); }

  // 厂商色叠在底色上的对比度不足时，朝与底色相反的方向调整
  function legible(c, alpha, base){
    var color = parseColor(c), bg = parseColor(base);
    if(contrast(over(color, alpha, bg), bg) >= MIN_CONTRAST) return color;
    var target = lumOf(bg) > 0.5 ? [0, 0, 0] : [255, 255, 255];
    var out = color;
    for(var k = 0.02; k <= 1.0001; k += 0.02){
      out = mix(color, k, target);
      if(contrast(over(out, alpha, bg), bg) >= MIN_CONTRAST) break;
    }
    return out;
  }

  // APCA-W3 0.0.98G-4g（WCAG 3 的候选算法）的感知对比度 Lc：深字浅底为正，浅字深底为负
  function apca(txtY, bgY){
    if(txtY < 0.022) txtY += Math.pow(0.022 - txtY, 1.414);
    if(bgY < 0.022) bgY += Math.pow(0.022 - bgY, 1.414);
    if(Math.abs(bgY - txtY) < 0.0005) return 0;
    var sapc;
    if(bgY > txtY){
      sapc = (Math.pow(bgY, 0.56) - Math.pow(txtY, 0.57)) * 1.14;
      return (sapc < 0.1 ? 0 : sapc - 0.027) * 100;
    }
    sapc = (Math.pow(bgY, 0.65) - Math.pow(txtY, 0.62)) * 1.14;
    return (sapc > -0.1 ? 0 : sapc + 0.027) * 100;
  }

  // 叠在图形上的字：用 APCA 在黑字与白字里挑感知对比度更高的那个
  function inkOn(c, alpha, base){
    var y = relLum(over(c, alpha, base));
    return Math.abs(apca(1, y)) >= Math.abs(apca(0, y)) ? '#ffffff' : '#000000';
  }

  // 页面主题色：每次调用现读，深浅色切换后重新上色即可跟随
  function theme(){
    var cs = getComputedStyle(document.documentElement);
    return {
      ink: cs.getPropertyValue('--ink').trim() || '#141a22',
      muted: cs.getPropertyValue('--muted').trim() || '#5f6b7a',
      line: cs.getPropertyValue('--line').trim() || '#e4e8ee',
      line2: cs.getPropertyValue('--line2').trim() || '#eef1f5',
      card: cs.getPropertyValue('--card').trim() || '#ffffff'
    };
  }

  window.AMRPalette = {rgba:rgba, mix:mix, legible:legible, inkOn:inkOn, theme:theme};
})();
""" % MIN_CONTRAST
