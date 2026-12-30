# 第三方声明

本项目代码以 MITNC-1.0 发布（见 [LICENSE](LICENSE)）。下列第三方组件与数据各有其许可，不受本项目许可影响。

## 运行时依赖

| 组件 | 版本要求 | 许可 | 项目主页 |
| --- | --- | --- | --- |
| [requests](https://pypi.org/project/requests/) | ≥2.31 | Apache License 2.0 | https://github.com/psf/requests |
| [plotly.py](https://pypi.org/project/plotly/) | ≥5.20 | MIT | https://github.com/plotly/plotly.py |
| [cryptography](https://pypi.org/project/cryptography/) | ≥42.0 | Apache-2.0 或 BSD-3-Clause | https://github.com/pyca/cryptography |
| Python (CPython) | 3.10+ | PSF License 2.0 | https://www.python.org |

`tabulate` 与 `wcwidth` 为可选依赖，均为 MIT 许可，仅在已安装时用于对齐控制台表格。

## 导出网页中内嵌的组件

默认导出的 HTML 为单文件，内联了 **plotly.js**；再分发该文件时需一并保留其许可声明。
页面末尾已内嵌下列声明：

```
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
```

## 数据与商标

- 评测数据来自 [Artificial Analysis](https://artificialanalysis.ai)，版权归其所有。
  本项目仅做二次加权与展示，不主张对原始数据的任何权利，亦不代表 AA 的观点。
- 页面中出现的厂商名称与图标（`assets/logos.json` 中的 SVG/位图）为各自所有者的商标，
  仅用于标识模型来源，不表示任何关联或背书。
- 使用本项目抓取数据时请遵守 AA 的服务条款，避免高频请求。
