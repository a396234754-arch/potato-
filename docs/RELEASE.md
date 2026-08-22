# 稳定版本验收

## 验收命令

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe -m pip install -e . --no-deps --no-build-isolation --no-index --disable-pip-version-check
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m football_quant doctor
.venv\Scripts\python.exe -m football_quant audit-time
.venv\Scripts\python.exe -m football_quant operations-status
.venv\Scripts\python.exe -m football_quant release-manifest
```

`release-manifest` 保存 Python、平台、核心依赖版本、Git HEAD、源码和运维脚本哈希。运行时预测还必须同时保留各自的 `audit_manifest` 和内容寻址对象。
`requirements.lock` 固定本项目已验证的顶层依赖版本；安装后必须以 `pip check` 和完整测试确认传递依赖一致。

## 稳定标签门槛

- 测试、依赖检查和健康检查通过。
- 新格式预测时间审计 0 failures；至少抽取一场重放完全一致。
- 修复后的每日、单场和周更任务均取得真实定时成功记录。
- 备份在独立空目录完成恢复演练。
- Git diff 已人工确认只含英超项目内容，用户明确授权后才提交和打标签。

历史运行报告、数据、模型和审计对象不直接提交 Git；它们通过备份归档和 SHA-256 清单绑定到稳定代码版本。
