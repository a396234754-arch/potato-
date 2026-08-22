# 英超量化分析

这是一个英格兰足球超级联赛（简称英超）胜平负量化预测项目。项目使用
`soccerdata`、Understat、football-data.org、API-Football 和 The Odds API
组合免费数据，通过 `penaltyblog` 的 Dixon–Coles 模型、滚动 xG 和 ClubElo
输出主胜、平局、客胜概率与公平赔率，并与去水后的市场概率比较。

## 1. 安装

需要 Python 3.10 或更高版本。项目已有本地虚拟环境时，直接安装：

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

重新创建环境：

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

密钥只保存在 Windows 用户环境变量，不要写进代码、README、命令参数或提交记录：

- `FOOTBALL_DATA_ORG_KEY`：当前英超赛程；
- `API_FOOTBALL_KEY`：历史统计、伤停和阵容；
- `THE_ODDS_API_KEY`：当前博彩公司 1X2 赔率；

## 2. 历史赛果与 xG

抓取英超历史赛果：

```powershell
.venv\Scripts\python.exe -m football_quant fetch `
  --seasons 2021-22 2022-23 2023-24 2024-25 2025-26 2026-27
```

抓取 Understat 英超 xG：

```powershell
.venv\Scripts\python.exe -m football_quant fetch-xg `
  --seasons 2023 2024 2025 2026 --output data/epl_xg.csv
```

xG 是赛后数据。预测一场比赛时只能使用该场开赛前已产生的历史 xG，不能使用
目标比赛自身的 xG。

抓取 ClubElo 球队历史和当天快照：

```powershell
.venv\Scripts\python.exe -m football_quant fetch-elo-history
.venv\Scripts\python.exe -m football_quant fetch-elo
```

## 3. 查看球队和预测

列出可用球队名称：

```powershell
.venv\Scripts\python.exe -m football_quant teams
```

基础 Dixon–Coles 预测：

```powershell
.venv\Scripts\python.exe -m football_quant predict Arsenal Liverpool
```

加入滚动 xG 和 Elo：

```powershell
.venv\Scripts\python.exe -m football_quant predict Arsenal Liverpool `
  --as-of 2026-05-25 `
  --xg-data data/epl_xg.csv `
  --elo-data data/clubelo/history.csv --elo-weight 0.1
```

输出包括 1X2 概率、公平赔率、预期进球、是否使用 xG 和 Elo。`--as-of` 应设为
目标比赛的开赛时间或更早，防止数据泄漏。

在同一次预测中加入已核验的市场数据与资金约束：

```powershell
.venv\Scripts\python.exe -m football_quant predict Arsenal Liverpool `
  --as-of 2026-08-21T19:00:00+00:00 `
  --xg-data data/epl_xg.csv `
  --elo-data data/clubelo/history.csv --elo-weight 0.1 `
  --odds 2.10 3.60 4.00 `
  --market-probabilities 0.47 0.29 0.24 `
  --bankroll 10000
```

也可以用 `--odds-snapshot <文件>` 直接读取唯一匹配且通过截点容差检查的赔率，
此时不要再传 `--odds` 或 `--market-probabilities`。

新升入英超、尚无英超训练记录的球队不能直接使用 Dixon–Coles。此时同时提供历史 Elo
和开赛前 Elo 快照，命令会自动改用在英超历史赛果上校准的 Elo 1X2 回退模型：

```powershell
.venv\Scripts\python.exe -m football_quant predict Arsenal "Coventry City FC" `
  --as-of 2026-08-21T19:00:00+00:00 `
  --elo-data data/clubelo/history.csv `
  --elo-snapshot data/clubelo/2026-08-09.csv
```

输出中的 `model_kind` 会明确标记为 `elo-only-new-team-fallback`。该模型不会伪造新球队
的英超 xG 历史；球队积累至少 6 场英超比赛后，常规模型才会自动恢复使用 Dixon–Coles。

## 4. 滚动回测

基础回测：

```powershell
.venv\Scripts\python.exe -m football_quant backtest `
  --test-start 2024-08-01 --output reports/backtest.csv
```

加入 xG 和 Elo：

```powershell
.venv\Scripts\python.exe -m football_quant backtest `
  --test-start 2024-08-01 `
  --xg-data data/epl_xg.csv --xg-alpha 1.0 `
  --elo-data data/clubelo/history.csv --elo-weight 0.1 `
  --output reports/backtest_xg_elo.csv
```

每场预测只使用比赛日期之前的数据。主要指标为 Accuracy、Log Loss 和 Brier Score。

## 5. 当前赛程

football-data.org 免费账户用于获取当前英超赛程：

```powershell
$env:FOOTBALL_DATA_ORG_KEY = Read-Host -MaskInput "football-data.org Key"
.venv\Scripts\python.exe -m football_quant football-data-fixtures `
  --start 2026-08-01 --end 2026-09-30 --leagues epl
$env:FOOTBALL_DATA_ORG_KEY = $null
```

API-Football 免费账户可检查英超覆盖并抓取允许赛季的数据：

```powershell
$env:API_FOOTBALL_KEY = Read-Host -MaskInput "API-Football Key"
.venv\Scripts\python.exe -m football_quant api-football-coverage `
  --season 2024 --leagues epl
.venv\Scripts\python.exe -m football_quant api-football-fixtures `
  --start 2024-08-01 --end 2024-09-30 --season 2024 --leagues epl
$env:API_FOOTBALL_KEY = $null
```

免费账户的赛季与字段覆盖会变化，执行前应先运行覆盖检查。

## 6. 两个预测截点

默认截点为：

- `24h`：开赛前 24 小时；
- `30m`：开赛前约 30 分钟。

查看一场比赛的计划截点：

```powershell
.venv\Scripts\python.exe -m football_quant snapshot-plan 12345678 `
  2026-09-01T20:00:00+01:00
```

API-Football 快照会抓取比赛、伤停和赛前赔率；`30m` 还会请求阵容：

```powershell
.venv\Scripts\python.exe -m football_quant api-football-snapshot 12345678 `
  2026-09-01T20:00:00+01:00 --horizon 24h
.venv\Scripts\python.exe -m football_quant api-football-snapshot 12345678 `
  2026-09-01T20:00:00+01:00 --horizon 30m
```

伤停、阵容和赔率必须保存预测截点当时的版本。确认首发只应在数据源明确提供后使用。

## 7. 赔率、去水和资金管理

The Odds API 抓取当前英超 1X2 赔率：

```powershell
$env:THE_ODDS_API_KEY = Read-Host -MaskInput "The Odds API Key"
.venv\Scripts\python.exe -m football_quant odds-snapshot `
  --horizon 24h --leagues epl --regions eu
.venv\Scripts\python.exe -m football_quant odds-snapshot `
  --horizon 30m --leagues epl --regions eu
$env:THE_ODDS_API_KEY = $null
```

快照保存原始博彩公司报价、逐家去水概率、市场共识概率、最佳可用赔率、抓取时间和
截点误差。`24h` 默认容差为 ±60 分钟，`30m` 默认容差为 ±15 分钟。
市场共识取各家去水概率的**中位数**，个别异常报价不会拉偏共识。

从最新赔率快照生成未来 30 天的抓取计划，不消耗 API credits：

```powershell
.venv\Scripts\python.exe -m football_quant odds-plan --days 30
```

计划会按快照中记录的最新剩余 credit 自动截断（每次抓取按 1 credit 估算），并在
输出中给出 `credit_estimate`、`quota_remaining` 和 `quota_truncated`，避免计划任务
静默耗尽免费额度。

手工比较模型和市场：

```powershell
.venv\Scripts\python.exe -m football_quant compare-market `
  --model 0.50 0.27 0.23 `
  --odds 2.10 3.60 4.00 `
  --market-probabilities 0.47 0.29 0.24 `
  --bankroll 10000
```

默认资金限制为 1/4 Kelly、至少 3 个百分点概率优势、单项最多资金的 1%、单场最多 2%。
所有下注比例参数都有上限校验，单项与单场比例不得超过 1。
这只是风险约束，不代表盈利保证。

## 8. 英超球员可用性

FPL 官方接口可保存英超球员可用性：

```powershell
.venv\Scripts\python.exe -m football_quant fpl-injuries --horizon 24h
.venv\Scripts\python.exe -m football_quant fpl-injuries --horizon 30m
```

FPL 数据是球员可用性，不是确认首发。缺阵判定使用与截点对应的出场概率字段：
`24h` 看 `chance_next_round`，`30m` 看 `chance_this_round`。FPL 的队名写法
（如 `Man Utd`、`Spurs`）会自动映射到模型的标准队名。可以把已保存的赛前上下文
附加到预测输出：

```powershell
.venv\Scripts\python.exe -m football_quant predict Arsenal Liverpool `
  --as-of 2026-08-21T19:00:00+00:00 `
  --fpl-snapshot data/fpl/injuries/24h/<快照>.json `
  --api-football-context data/api_football/snapshots/<比赛ID>/<快照>.json
```

命令只提取主客队的缺阵球员、伤停和确认首发，并检查快照不得晚于开赛时间且必须落在
对应截点容差内。
这些上下文尚未自动转化为球队强度或预期进球调整；必须先积累带时间戳的历史快照并完成
球员影响模型回测，才能安全加入概率。

## 9. 自动任务

先预览 Windows 计划任务：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File scripts/install_odds_tasks.ps1 -Days 30 -InstallWeeklyRefresh -WhatIf
```

确认计划无误后去掉 `-WhatIf`。计划任务依赖 Windows 用户环境变量
`THE_ODDS_API_KEY`，并在两个截点分别保存赔率和 FPL 球员可用性。

## 10. 测试

```powershell
.venv\Scripts\python.exe -m pytest -q
```

## 11. 一键检查与最终配置

只读健康检查会验证依赖、完整测试、核心数据、升班马 Elo 回退、双截点快照、密钥是否
存在以及 Windows 计划任务数量；不会显示密钥内容：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File scripts/project_doctor.ps1
```

首次配置或需要更换密钥时，运行下面一条命令。密钥在本机遮罩输入并保存到 Windows
用户环境变量，不要发送到聊天窗口：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File scripts/complete_setup.ps1 `
  -ConfigureKeys -RefreshData -InstallTasks
```

如果密钥已经配置，省略 `-ConfigureKeys`：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File scripts/complete_setup.ps1 -RefreshData -InstallTasks
```

该流程会重新安装本地包、运行测试、刷新未来 60 天赛程、赔率发现数据和当天 ClubElo，
然后安装未来 30 天的 T−24h/T−30m 抓取任务及每周刷新任务。每个截点任务会依次保存
赔率、FPL 球员可用性，并运行 `predict-snapshot` 自动生成批量预测报告到
`reports/predictions/<截点>/`。每周任务还会更新已完成赛果、英超 xG 和球队 Elo 历史，
使模型在赛季进行中持续吸收新数据，并自动结算已有预测到
`reports/live_evaluation.csv`。
周更还会重跑扩展窗口回测、更新免费市场融合参数，并生成
`reports/live_calibration.json` 概率可靠性报告。

自动截点默认使用 `10000` 个虚拟资金单位进行受限 Kelly 资金管理；这只是影子运行本金，
不代表真实货币。手动调用 `scripts/capture_odds.ps1` 时可用 `-Bankroll` 覆盖。

周更会优先在线更新 ClubElo 和历史赛果；若公共站点临时不可用，但本地已有非空有效数据，
任务会保留缓存继续运行，并在 `reports/scheduled/odds-refresh.log` 中标记
`elo_cached=True`、`elo_history_cached=True` 或 `matches_cached=True`。

如果只想手工处理一份已通过时间容差检查的赔率快照：

```powershell
.venv\Scripts\python.exe -m football_quant predict-snapshot `
  --odds-snapshot data/odds/24h/<快照>.json `
  --elo-snapshot data/clubelo/<日期>.csv `
  --fpl-snapshot data/fpl/injuries/24h/<快照>.json
```

模型配置可通过 `--xi`、`--xg-alpha` 和 `--elo-weight` 调整（默认分别为 `0.001`、
`1.0` 和 `0.1`），并随预测工件一起保存供重放验证。同一秒内已存在的工件不会被
静默覆盖，重复抓取会直接报错。

手工结算已保存预测：

```powershell
.venv\Scripts\python.exe -m football_quant evaluate-live
```

输出包含 Accuracy、Log Loss、Brier、累计下注额、盈亏和 ROI。相同比赛与截点存在多份
快照时，只采用截点误差绝对值最小的一份，避免重复结算。

## 12. 免费市场融合与时间外校准

football-data.co.uk 的本地缓存包含平均 1X2 赔率，可离线加入历史比赛：

```powershell
.venv\Scripts\python.exe -m football_quant enrich-market-history
```

生成严格扩展窗口预测；每场预测只使用目标比赛之前的数据：

```powershell
.venv\Scripts\python.exe -m football_quant backtest `
  --test-start 2022-08-01 `
  --xg-data data/epl_xg.csv `
  --elo-data data/clubelo/history.csv --elo-weight 0.1 `
  --output reports/backtest_market.csv
```

使用早期赛季拟合球队模型/市场融合权重，以 2025/26 整季作时间外验证：

```powershell
.venv\Scripts\python.exe -m football_quant calibrate-market `
  --backtest reports/backtest_market.csv `
  --validation-start 2025-08-01 --min-train 500
```

部署参数保存到 `models/market_calibration.json`，验证指标和可靠性分箱保存到
`reports/market_calibration.json`。实时样本积累后可随时生成报告：

```powershell
.venv\Scripts\python.exe -m football_quant calibration-report
```

FPL 免费快照现在会保留分钟、首发、积分、价格和影响力字段，并在赛前上下文计算球员
缺阵影响占比。由于没有足够长的逐时历史 FPL 快照，人员权重暂时保持为零，只积累特征，
达到足够已结算样本后再拟合，避免主观调参污染概率。英超赛程疲劳特征同样经过时间外
消融；只有验证集稳定改善时才部署非零权重。

## 建模边界

- 目标比赛自身的赛果、xG、阵容或赛后统计不得进入赛前特征；
- ClubElo 快照日期不得晚于目标比赛开赛时间；
- 赔率、伤停和阵容必须使用对应预测截点保存的版本；
- 模型概率与市场去水概率分别保留，以便检验模型是否真正优于市场；
- 球员缺阵影响和赛程疲劳已形成可校准特征；验证不足时权重自动保持为零；
- 实际决策概率保留球队模型、赛程调整、人员调整、市场和融合五层，便于逐层审计；
- 免费接口可能限制赛季、赔率或确认首发，需要在运行时检查实际覆盖。

## 完整评估、时间审计与重放

```powershell
.venv\Scripts\python.exe -m football_quant evaluate-live
.venv\Scripts\python.exe -m football_quant audit-time
.venv\Scripts\python.exe -m football_quant operations-status
.venv\Scripts\python.exe -m football_quant replay-prediction reports\predictions\24h\<文件>.json
.venv\Scripts\python.exe -m football_quant release-manifest
```

`reports/live_metrics.json` 分别报告 T−24h、T−30m 和总体的 Log Loss、Brier、ECE、
命中率、市场增量、CLV、虚拟 ROI、最大回撤及 bootstrap 95% 置信区间。没有可靠的
时点收盘价时 CLV 保持为空。新预测会按赔率捕获时间截断训练数据，并把输入文件按
SHA-256 去重保存到 `reports/audit/objects/`，可验证时间完整性并逐场重放。

运行与恢复步骤见 `docs/RECOVERY.md`，稳定版本门槛见 `docs/RELEASE.md`。

## 已验证状态

- Python 3.12 本地环境安装正常；
- 历史赛果、Dixon–Coles、滚动 xG、ClubElo、1X2 概率和公平赔率可运行；
- 扩展窗口回测、去水市场比较和受限 Kelly 资金管理可运行；
- T−24h/T−30m 截点、容差过滤和零调用计划可运行；
- football-data.org 当前英超赛程、The Odds API 英超赔率和 FPL 可用性已接入；
- 单场预测可直接整合赔率快照、去水市场概率、资金建议和赛前人员上下文；
- 免费历史平均赔率、时间外市场融合、可靠性分箱与每周自动再校准可运行；
- 联网命令要求相应环境变量已配置，自动任务需要单独安装。
