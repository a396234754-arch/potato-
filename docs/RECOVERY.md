# 英超量化项目运行与恢复手册

适用范围仅为英超。杯赛、欧战和国家队数据只能作为英超赛前负荷特征，不能创建其他赛事预测。

## 正常运行条件

- Windows 用户保持登录；电脑开机、联网，系统时钟自动同步。
- `FootballQuant-Odds-DailyPlanner` 每日 06:00 补建未来截点任务。
- 单场任务分别在 T−24h 与 T−30m 运行；`FootballQuant-Odds-WeeklyRefresh` 每周一 09:00 更新数据、回测和校准。
- 任务设置为错过后补跑、唤醒电脑、联网后启动、失败最多重试三次；单场上限 15 分钟，维护任务上限 2 小时。

## 每日检查

```powershell
.venv\Scripts\python.exe -m football_quant operations-status
.venv\Scripts\python.exe -m football_quant audit-time
```

检查 `reports/operations_status.json`：`failures` 必须为 0。`warnings` 必须逐条解释；旧预测缺少新审计字段时可以记录为 legacy warning，但新预测不允许缺少时间字段。

时间审计同时报告 `controlled_warnings` 与 `actionable_warnings`。不可修改的旧预测缺少后来新增的字段，以及未参与概率计算的零权重上下文，归入受控告警；它们保留审计记录，但不触发当前运营告警。任何新审计工件缺少时间字段、存在赛后数据或时间越界，必须归入可行动告警或失败，不能降级为受控告警。`project_health` 告警会在运营总览中列出具体检查名称；数据源超过硬新鲜度门槛时仍直接失败。

## 故障恢复

1. **漏跑或电脑关机**：恢复联网和登录，任务的 `StartWhenAvailable` 会补跑。若已过开赛时间，不得重新计算；只能补发赛前已存在的预测文件。
2. **赔率/FPL/API 失败**：检查相应日志中的退出码、联网状态和官方限额。不得在日志或聊天中粘贴密钥。恢复后等待自动重试，仍失败再手工运行对应脚本。
3. **陈旧快照**：先运行每日规划脚本；只为尚未开赛的比赛重新捕获。赛后不得回填赛前快照。
4. **周更失败**：保留旧模型与缓存，查阅 `reports/scheduled/odds-refresh.log`。数据更新、回测、校准全部通过后才替换模型；失败时不得删除最后一个可用版本。
5. **模式或字段变化**：停止部署新特征，把权重回退为 0；保存异常原始响应的脱敏副本并补测试。
6. **时钟错误**：暂停预测任务，同步 Windows 时间后运行 `audit-time`。任何捕获时间不可信的预测标为无效，不纳入严格样本。

## 回滚与重放

- 每次新预测会将原始输入按 SHA-256 去重保存到 `reports/audit/objects/`。
- 使用 `python -m football_quant replay-prediction <预测JSON>` 验证源哈希并重放概率层。
- 模型/校准回滚时恢复备份中的 `models/`，不要修改已经发布的预测 JSON。

## 备份与恢复

```powershell
powershell.exe -File scripts\backup_state.ps1
powershell.exe -File scripts\restore_state.ps1 -Archive <zip> -Destination <空目录>
```

备份包含 `data/`、`models/`、`reports/`、源码、脚本和文档；明确排除 `.env`、虚拟环境和任何用户环境变量。恢复只能写入不存在的空目标目录，先运行测试、`doctor`、`audit-time` 和一次 `replay-prediction`，确认后再切换任务路径。
