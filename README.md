# WaitingLi的AI模型评分榜

抓取 [Artificial Analysis](https://artificialanalysis.ai) 的公开评测数据，按自定义权重合成一个总分，
导出为可离线打开、可直接转发的单文件网页。

## 产出

- `WaitingLi的AI模型评分榜.html`：内联图表库，双击即开
- `docs/index.html`：图表库走 CDN 的轻量版，提交后由 GitHub Pages 自动发布

页面提供综合排名、可勾选模型与维度的雷达图 / 分组柱状图、总分对每任务成本 / 输出 token / 耗时的散点图。

## 快速开始

```bash
pip install -r requirements.txt
python update.py --open        # 抓取 -> 计算 -> 导出 -> 打开成品
```

国内访问 AA 需要代理，二选一：

```bash
# 1) 写进本机配置（config.local.json 已列入 .gitignore）
cp config.local.example.json config.local.json     # 然后把 proxy.url 改成自己的代理地址

# 2) 或临时用环境变量
AMR_PROXY=http://127.0.0.1:<端口> python update.py
```

| 情况 | 命令 |
| --- | --- |
| 不确定代理通不通 | `python scraper.py --check` |
| 境外网络直连 | `python scraper.py --no-proxy && python calculator.py && python exporter.py` |
| 抓取失败但仍要用旧快照出页 | `python update.py --allow-degraded`（页面会标注降级） |

抓取失败时**不产出任何文件**，上一次的页面保持原样。

## 怎么改

| 想做的事 | 改哪里 | 命令 |
| --- | --- | --- |
| 调权重 | `config.json` -> `weights` | `python calculator.py && python exporter.py` |
| 试算模型 | — | `python update.py probe "模型名"`（同名歧义时加 `--slug`） |
| 加模型 | — | `python update.py add "模型名"`（同名歧义时加 `--slug`） |
| 删模型 | — | `python update.py remove "模型名"` |
| 看清单 | — | `python update.py list` |
| 校验名称匹配 | — | `python update.py check` |
| 换评测版本 | `bench.py` -> `SLOTS` 指向的条目 | `python update.py` |

- `weights` 的键必须与 `bench.py` 里的评分因子一致，不一致时启动即报错。
- 手动编辑模型清单时，填写榜单名称 `name` 和对应的 AA slug `aa_slug`；`add` 会把匹配到的 slug 写入清单。
- 评测口径（用哪个 benchmark、哪个版本、对应评测接口里哪个字段、Elo 参照模型）统一在 `bench.py`。
- 成本 / 输出 token / 耗时三项的口径在 `bench.py` 与 `usage.py`，按 `weights` 中参与这三项的评分因子权重进行加权平均。

## 评分方法

两条第一性原理：

1. **各维度统一用 0–100 表示，并且有真实零点。** 通过率本身就是百分数；Elo 按 `p = 100 / (1 + 10 ^ ((参照 Elo − 模型 Elo) / 400))` 折算为对参照模型的胜率，50 分表示与参照模型的 Elo 持平。
2. **总分采用加权几何平均。** 目的是让短板更明显地拉低总分，减少高分项对低分项的补偿。设各维度分数为 `sᵢ`，对应权重为 `wᵢ`，总分为 `s₁^w₁ × … × sₙ^wₙ`。

维度缺少数据时按 0 计入，总分随之归零；页面用红色和 `⚠` 标记缺数据的模型。

当前评测版本、评分因子和 Elo 参照见 [bench.py](bench.py)，权重见 [config.json](config.json)。

## 常见问题

| 现象 | 原因 | 怎么办 |
| --- | --- | --- |
| 某个模型整行全为 0 | 名称没有匹配到 AA 条目 | 在 `config.json` 里为其填入 `aa_slug`（取自 AA 模型页 URL） |
| 分数与 AA 官网不一致 | 用的是当前启用的版本与字段，Elo 做过折算，总分按自定义权重计算 | 见上面“评分方法” |

## 数据来源与免责声明

评测数据来自 [Artificial Analysis](https://artificialanalysis.ai)，版权归其所有。
本项目仅对原始数据做二次加权与展示，不代表 AA 的观点，亦不对数据准确性作任何担保。
商标归属与数据使用约定见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

## 许可

代码以 [MIT No Attribution (MIT-0)](LICENSE) 发布，可自由使用、修改、再分发，无需署名。
第三方依赖的许可见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
