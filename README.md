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
- **改配置即改榜单**：增减模型、调权重只动 `config.json`；评测口径统一在 `bench.py`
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
├── config.json                 # 模型清单、权重（唯一需要手改的核心配置）
├── config.local.example.json   # 代理配置模板，复制为 config.local.json 使用
├── bench.py                    # 评测口径：benchmark 条目、槽位、Elo 参照、版本巡检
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

### 1. 取数与归一化

评测口径定义在 `bench.py`，一个条目由 `slug` 与版本组成，id 写作 `slug@version`；
`family` 只用于显示和判断同族。字段名只写在条目里，取数只读当前条目的字段：有值就计入，没有就记缺失。

| 分项 | 当前条目 | AA 字段 | 归一化 |
| --- | --- | --- | --- |
| FC FrontierCode | `frontiercode@2.0` | `frontierCode20` | ×100 |
| TB Terminal-Bench | `terminalbench@4.1` | `terminalBench41` | ×100 |
| Auto AutomationBench | `automationbench@aa` | `automationBenchPartialScore` | ×100 |
| Brief AA-Briefcase | `briefcase@1.1` | `briefcaseBreakdown.overall.elo` | 胜率 |
| Literate | `personalitybench.literate@1.0` | `personalityBench.scores.literate` | 胜率 |
| Scannable | `personalitybench.scannable@1.0` | `personalityBench.scores.scannable` | 胜率 |

Briefcase 与 PersonalityBench 的原始值是 Elo。Elo 由成对判断拟合而来，只有相对含义、没有绝对零点，
不能直接和通过率放在同一个乘积里。三项统一折算为**相对参照模型的胜率**：

```
p = 100 / (1 + 10 ^ ((参照 Elo − 该模型 Elo) / 400))
```

400 是 Elo 的定义单位（400 分差对应 10:1 的胜算）。参照取该维的中位水平，
因此 50 表示与参照持平、接近 0 表示几乎赢不了、接近 100 表示几乎全胜。

参照只记录模型身份，Elo 每次运行重新读取——评测池整体重新居中时，两边同幅移动，差值不变。
参照缺任何一个，本轮不产出并报出是哪一维。

### 2. 合成

```
Lang  = √(Literate × Scannable)
Score = FC^0.40 × TB^0.15 × Auto^0.15 × Brief^0.15 × Lang^0.15
```

- 权重 `FC 0.40`，其余各 `0.15`
- 五个分项都是 0–100 的比例量，且都有真实零点（通过率 / 胜率）
- 采用几何平均而非算术平均：有意惩罚短板，避免"高分补低分"
- 任何一项为 0，总分即为 0

### 3. 缺失数据

某维在 AA 上没有当前条目的数据时记 0，并在网页中把该模型与缺失分项标红、行尾加 `⚠`。
因为分项有真实零点，缺失会直接把该行总分拉成 0，所以缺失行一定落在榜尾。
**只有旧版本 benchmark 数据的模型按缺失计**，不同版本不混算。
整行全 0 通常意味着名称未匹配成功，需在 `config.json` 中指定 `aa_slug`。

### 4. 对照条目

`bench.py` 的 `VIRTUAL_TWINS` 可以把某个模型的指定维度固定在给定值上再算一行，
用来单独显示某一维的拖累幅度。生成的条目与榜单同列、参与排序，以紫色底与左侧竖线标记，
名称为「源模型 + 后缀」。

只有源模型在清单里时才生成。它不写入 `config.json`，也不进入抓取流程——
分项直接来自源模型，只替换列出的维度。

## 评测口径

同一轮榜单里所有模型共用同一版本。版本与字段定义在 `bench.py` 的 `BENCHMARKS`，
槽位通过 `SLOTS` 指向具体条目；换 benchmark 时新增一条并把槽位指过去，
不在旧名字下追加版本。旧条目保留可追溯，但不会被自动选用。

`scraper.py` 每次运行会做一次巡检，**只报告事实，不改变口径**：

- 注册表里存在更新的同族条目（附该字段在目录与你清单里的命中数）
- 站点 Index 描述中出现的版本与当前启用不同
- 站点描述里匹配不到版本声明（说明本次没做成站点比对）

是否切换由人决定，改 `SLOTS` 里的一行即可。若某槽位的字段在整个目录里命中 0，
本轮不产出（上一次的页面保持原样），并列出该槽位及同前缀字段的实际命中数，不推断原因。

模型版本的选择同理：同一模型可能有多个发布版本，解析优先级为
**有评测数据 > 未废弃 > 名称精确 > 发布更新**，并在同名歧义时抓取详情页确认哪一条带数据。
遇到"精确同名但已废弃、现役版本带日期后缀"的情况（如 `DeepSeek V4.1 Flash` → `1017`），
会自动升级到有数据的最新迭代并提示。

## 配置说明

`config.json` 关键字段：

```jsonc
{
  "weights": {"FC": 0.40, "TB": 0.15, "Auto": 0.15, "Brief": 0.15, "Lang": 0.15},
  "proxy": {"enabled": true, "url": null},     // 真实地址写 config.local.json
  "source": {
    "base_url": "https://artificialanalysis.ai",
    "list_path": "/models",
    "model_path": "/models/{slug}",
    "timeout": 45,
    "retries": 2
  },
  "models": [
    {"name": "Claude Fable 5.2", "aa_slug": null, "aliases": ["Fable 5.2"], "enabled": true}
  ]
}
```

- `weights` 的键必须与 `bench.COMPONENTS`（FC / TB / Auto / Brief / Lang）一致，不一致启动即报错
- `name` 为展示名；`aa_slug` 非空时直接按其抓取，跳过名称解析
- `aliases` 补充匹配名，`enabled` 控制是否计入
- 评测口径（用哪个 benchmark、哪个版本、对应哪个字段、Elo 参照）不在 config 里，统一在 `bench.py`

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
| 当前口径的字段在目录里命中 0 | 不写任何文件，退出码 3，列出槽位与同前缀字段命中数 | 不做降级，同样退出 3 |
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
本项目使用 FrontierCode 2.0 / Terminal-Bench 4.1 等当前版本字段，Elo 类指标按相对参照模型的胜率折算，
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
