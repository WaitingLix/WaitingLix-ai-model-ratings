# WaitingLi的AI模型评分榜

[English](#english) | 简体中文

抓取 [Artificial Analysis](https://artificialanalysis.ai) 的公开评测数据，按自定义权重合成单一分数，
导出为一个可离线打开、可直接转发的单文件网页。

> 本项目不复跑测试。分数是对已发布评测数据的二次加权，重视"没有短板"而非单项刷分。

---

## 特性

- **单文件交付**：导出的 HTML 内联图表库，无需服务器，双击即开，可直接发邮件或微信
- **可交互**：勾选模型与维度实时重绘雷达图 / 分组柱状图，无需联网
- **深色模式**：跟随系统，可手动切换并记忆偏好
- **手机适配**：窄屏下表格横向滑动、模型名列冻结
- **改配置即改评测**：增减模型、调权重只动 `config.json`，无需改代码
- **可复现**：图表由数据文件直接渲染；降级出页会被显式标注，不会用旧数据冒充新结果

## 快速开始

```bash
pip install -r requirements.txt

python update.py            # 抓取 → 计算 → 导出
python update.py --open     # 同上，并打开成品
```

产物为 `WaitingLi的AI模型评分榜.html`（文件名取自 `content.py` 的 `TITLE`），与脚本同目录。

抓取失败时默认**不产出**，上一次的页面保持原样；确需用历史快照出页时加 `--allow-degraded`。

## 目录结构

```
.
├── config.json                 # 模型清单、权重、指标口径（唯一需要手改的核心配置）
├── config.local.example.json   # 代理配置模板，复制为 config.local.json 使用
├── scraper.py                  # 抓取 AA 数据 → data/raw.json，成功后写快照
├── calculator.py               # 归一化 + 加权几何平均 → data/results.json
├── exporter.py                 # 渲染单文件静态网页
├── table.py                    # 排行榜表格 HTML
├── content.py                  # 标题与开篇说明
├── update.py                   # 一键编排与模型增删
├── requirements.txt
├── assets/logos.json           # 厂商图标缓存（首次抓取自动生成）
└── data/                       # 中间结果与快照（自动生成）
```

## 评分方法

### 1. 归一化到 0–100

| 分项 | AA 字段（按顺序回退） | 原始形态 | 归一化 |
| --- | --- | --- | --- |
| FC FrontierCode | `frontierCode20` → `frontierCode` | 0–1 | ×100 |
| TB Terminal-Bench | `terminalBench41` → `terminalBench40` → `terminalbenchHard` | 0–1 | ×100 |
| Auto AutomationBench | `automationBenchPartialScore` | 0–1 | ×100 |
| Brief AA-Briefcase | `briefcaseBreakdown.overall.elo` | Elo | ÷20 |
| Literate | `personalityBench.scores.literate` | Elo | ÷20 |
| Scannable | `personalityBench.scores.scannable` | Elo | ÷20 |

PersonalityBench 原始值是 Elo（约 500–1400），并非百分制，因此与 Briefcase 同规则 ÷20
（1000 → 50，约中位水平）。可在 `config.json` 中把 `scale` 改为 `elo_percentile`（按候选集算分位）
或 `percent`（已是 0–100）。

### 2. 合成

```
Lang  = √(Literate × Scannable)
Score = (FC+10)^0.40 × (TB+10)^0.15 × (Auto+10)^0.15 × (Brief+10)^0.15 × (Lang+10)^0.15 − 10
```

- 权重 `FC 0.40`，其余各 `0.15`
- 中间 +10 平移避免某项为 0 时乘积归零，末尾再减 10 抵消，最终落在 **0–100**
- 采用几何平均而非算术平均：有意惩罚短板，避免"高分补低分"

### 3. 缺失数据

某维在 AA 上无数据时记 0（平移后 = 10），并在网页中把该模型与缺失分项标红、行尾加 `⚠`。
整行全 0 通常意味着名称未匹配成功，需在 `config.json` 中指定 `aa_slug`。

## 评测版本对齐

AA 的评测会迭代，旧字段仍保留在数据中但已停更。当前站点主推：

| 分项 | 主推版本 | 字段 | 旧字段 |
| --- | --- | --- | --- |
| FrontierCode | FrontierCode-AA **2.0** | `frontierCode20` | `frontierCode`（v1.0） |
| Terminal-Bench | **4.1** | `terminalBench41` | 4.0 / Hard |

两者分数差异不小（例：Claude Fable 5.2 的 FC 在 v1.0 为 56.2，2.0 为 48.8）。
`scraper.py` 会从页面的 Index 描述中解析版本号写入 `meta.bench_versions`，
若配置取的字段落后于站点主推版本会直接告警。

模型版本同理：同一模型可能有多个发布版本，解析优先级为
**有评测数据 > 未废弃 > 名称精确 > 发布更新**，并在同名歧义时抓取详情页确认哪一条带数据。
遇到"精确同名但已废弃、现役版本带日期后缀"的情况（如 `DeepSeek V4.1 Flash` → `1017`），
会自动升级到有数据的最新迭代并提示。

## 配置说明

`config.json` 关键字段：

```jsonc
{
  "weights": {"FC": 0.40, "TB": 0.15, "Auto": 0.15, "Brief": 0.15, "Lang": 0.15},
  "offset": 10,                                // 平移量，公式首尾各用一次
  "proxy": {"enabled": true, "url": null},     // 真实地址写 config.local.json
  "source": {
    "base_url": "https://artificialanalysis.ai",
    "list_path": "/models",
    "model_path": "/models/{slug}",
    "timeout": 45,
    "retries": 2,
    "metrics": {
      "FC": {
        "label": "FrontierCode",
        "fields": ["frontierCode20", "frontierCode"],  // 按顺序回退取值
        "scale": "fraction"                            // fraction | percent | elo_div20 | elo_percentile
      }
    }
  },
  "models": [
    {"name": "Claude Fable 5.2", "aa_slug": null, "aliases": ["Fable 5.2"], "enabled": true}
  ]
}
```

- `name` 为展示名；`aa_slug` 非空时直接按其抓取，跳过名称解析
- `aliases` 补充匹配名，`enabled` 控制是否计入
- `offset` 在公式首尾各用一次，改它不影响总分，只影响内部计算尺度

## 代理

`config.json` 只留开关，真实地址写在本机 `config.local.json`（已 gitignore）：

```jsonc
{ "proxy": { "enabled": true, "url": "http://127.0.0.1:<端口>" } }
```

首次使用：复制 `config.local.example.json` 为 `config.local.json` 后填写。
也可用环境变量临时覆盖，优先级最高：

```bash
AMR_PROXY=http://127.0.0.1:<端口> python update.py
```

解析顺序：**环境变量 > config.local.json > config.json**，端口从 URL 自动提取。
连通性自检：`python scraper.py --check`（不打印地址）。境外网络可 `--no-proxy` 直连。

## 常用命令

| 目的 | 命令 |
| --- | --- |
| 更新评分 | `python update.py` |
| 更新并打开 | `python update.py --open` |
| 新增模型 | `python update.py add "Kimi K3.2"` |
| 指定 slug 新增 | `python update.py add "GLM 5.3" --slug glm-5-3` |
| 删除模型 | `python update.py remove "Step 5"` |
| 查看清单 | `python update.py list` |
| 校验全部匹配 | `python update.py check` |
| 只重算不抓取 | `python calculator.py && python exporter.py` |

新增模型时会先校验：查不到就拒绝并列出相近候选；命中多个版本则要求用 `--slug` 指定，不做猜测。

## 抓取机制

AA 为 Next.js 服务端渲染，数据压在内嵌的 `self.__next_f.push([...])` 流中，`requests` 即可解析，
无需浏览器。流程：读取代理 → 抓 `/models` → 解析模型对象与发布目录 → 名称解析 →
缺失项补抓 `/models/<slug>` → 换算写盘。

失败处理：

| 情况 | 默认行为 | `--allow-degraded` |
| --- | --- | --- |
| 代理未配置 / 端口不通 / 抓取异常 | 不写任何文件，退出码 3，页面保持原样 | 用 `data/last_good.json` 快照出页 |
| 抓取成功 | 写 `raw.json` 并刷新 `last_good.json`，退出码 0 | 同左 |

降级出页时 `meta.degraded = true`，页头显示横幅标注快照时间与失败原因，
页头时间戳为**数据时间**而非导出时间。

## 常见问题

**分数为何不等于各维平均？**
总分由几何平均合成，某一项偏低会显著拉低总分，这是刻意设计。

**某个模型完全对不上？**
检查 `data/raw.json` 中该模型的 `aa_slug` 是否为 `null`；为 `null` 说明 AA 上无同名条目，
可在 `config.json` 中补 `aa_slug`（取自 AA 模型页 URL）。

**改了权重需要重新抓取吗？**
不需要，改 `config.json` 后执行 `python calculator.py && python exporter.py` 即可。

**为什么分数与 AA 官网不同？**
本项目使用 FrontierCode 2.0 / Terminal-Bench 4.1 等当前版本字段，Elo 类指标做了 ÷20 折算，
且总分为自定义加权，AA 本身并不计算此分数。

## 数据来源与免责声明

评测数据来自 [Artificial Analysis](https://artificialanalysis.ai)，版权归其所有。
本项目仅做二次加权与展示，不代表 AA 的观点，亦不对数据准确性作任何担保。
页面中出现的厂商名称与图标为其各自商标。请勿高频抓取。

## 许可

代码以 [MIT No Attribution (MIT-0)](LICENSE) 发布，可自由使用、修改、再分发，无需署名。
第三方依赖与数据来源的许可见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

---

## English

A personal leaderboard builder for AI models. It fetches public benchmark data from
[Artificial Analysis](https://artificialanalysis.ai), re-weights it with a geometric mean that
penalizes weak spots, and exports a **single self-contained HTML file** — interactive charts,
dark mode, mobile friendly, works offline.

```bash
pip install -r requirements.txt
python update.py --open
```

Licensed under MIT-0. Benchmark data © Artificial Analysis.
