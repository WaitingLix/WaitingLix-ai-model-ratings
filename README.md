# WaitingLi的AI模型评分榜

抓 [Artificial Analysis](https://artificialanalysis.ai) 的公开评测数据，按自定义权重合成单一分数，
导出成一个可离线打开、可直接转发的单文件网页。

产出：

- `WaitingLi的AI模型评分榜.html` — 内联图表库，双击即开
- `docs/index.html` — 图表库走 CDN 的轻量版，提交后 GitHub Pages 自动发布
- 勾选模型与维度实时重绘雷达图 / 分组柱状图；深色模式跟随系统
- 总分对每任务成本 / 输出 token / 耗时的散点图

## 快速开始

```bash
pip install -r requirements.txt
python update.py --open        # 抓取 → 计算 → 导出 → 打开成品
```

国内访问 AA 需要代理，二选一：

```bash
# 1) 写进本机配置（config.local.json 已 gitignore）
cp config.local.example.json config.local.json     # 然后把 proxy.url 填成自己的端口

# 2) 或临时用环境变量
AMR_PROXY=http://127.0.0.1:<端口> python update.py
```

| 情况            | 命令                                                                           |
| ------------- | ---------------------------------------------------------------------------- |
| 不确定代理通不通      | `python scraper.py --check`                                                  |
| 境外网络直连        | `python scraper.py --no-proxy && python calculator.py && python exporter.py` |
| 抓取失败但仍要用旧数据出页 | `python update.py --allow-degraded`（页面会标注降级）                                 |

抓取失败时**不产出任何文件**，上一次的页面保持原样。

## 怎么改

| 想做的事         | 改哪里                        | 命令                                                  |
| ------------ | -------------------------- | --------------------------------------------------- |
| 调权重          | `config.json` → `weights`  | `python calculator.py && python exporter.py`        |
| 加模型          | —                          | `python update.py add "Kimi K3.2"`（同名歧义时加 `--slug`） |
| 删模型          | —                          | `python update.py remove "Step 5"`                  |
| 看清单 / 校验名称匹配 | —                          | `python update.py list` / `python update.py check`  |
| 换评测版本        | `bench.py` → `SLOTS` 指向的条目 | `python update.py`                                  |
| 改标题与开篇说明     | `content.py`               | `python exporter.py`                                |
| 改散点图外观       | `scatter.py` → `TUNING`    | `python exporter.py`                                |
| 改排名柱状图外观     | `ranking.py` → `TUNING`    | `python exporter.py`                                |
| 改厂商色与字色      | `palette.py`               | `python exporter.py`                                |

- `weights` 的键必须与评分因子一致（FC / TB / Auto / Brief / Lang），不一致启动即报错
- 评测口径（用哪个 benchmark、哪个版本、对应评测接口里哪个字段、Elo 参照模型）统一在 `bench.py`
- 成本 / 输出 token / 耗时三项的口径在 `bench.py` 与 `usage.py`，按 `weights` 里 FC / TB / Auto / Brief 的权重加权平均

## 评分方法

两条第一性原理：

1. **所有分项先对齐成"0–100 的比例量，且有真实零点"。** 通过率类（FC / TB / Auto）直接 ×100；
   Elo 类（Brief / Literate / Scannable）没有绝对零点，折算成"相对参照模型的胜率"：
   `p = 100 / (1 + 10 ^ ((参照 Elo − 该模型 Elo) / 400))`。参照取该维的中位模型，所以 50 表示与参照持平。
2. **总分用加权几何平均，而不是算术平均。** 这是刻意的：任何一项短板都会显著拉低总分，避免"高分补低分"。

```
Lang  = √(Literate × Scannable)
Score = FC^w × TB^w × Auto^w × Brief^w × Lang^w        # 各项的权重 w 写在 config.json → weights
```

某维在 AA 上没有当前版本的数据时记 0：该模型总分随之为 0、必然落在榜尾，页面把该模型标红并加 `⚠`。

## 常见问题

| 现象           | 原因                         | 怎么办                                          |
| ------------ | -------------------------- | -------------------------------------------- |
| 某个模型整行全 0    | 名称没匹配上 AA 条目               | 在 `config.json` 给它填 `aa_slug`（取自 AA 模型页 URL） |
| 分数和 AA 官网不一样 | 用的是当前版本字段，Elo 折算过，总分是自定义加权 | 见上面"评分方法"                                    |

## 数据来源与免责声明

评测数据来自 [Artificial Analysis](https://artificialanalysis.ai)，版权归其所有。
本项目仅做二次加权与展示，不代表 AA 的观点，亦不对数据准确性作任何担保。
页面中出现的厂商名称与图标为其各自商标。请勿高频抓取。

## 许可

代码以 [MIT No Attribution (MIT-0)](LICENSE) 发布，可自由使用、修改、再分发，无需署名。
第三方依赖与数据来源的许可见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
