# LCEDA-Art2PCB 官方 5+1 组端到端真机验收报告

- **实测时间**：`2026-12-09 23:10:07`
- **嘉立创EDA 客户端**：`JLCEDA Pro 4.1.128.eafc08c8`
- **综合结论**：**`PASS`**（`6/6` 全部通过）

| 用例编号 | 验收场景 | 结论 | 耗时 (s) | 真机实测指标与关键证据 |
| :--- | :--- | :--- | :--- | :--- |
| **N1** | 90×55mm 双面黑金沉金版画书签 | **`PASS`** | 67.7 | boardColor=black, format_valid=True, reopen=True, DRC=0, vertices=3778 |
| **N2** | 75mm 内白油彩印异形钥匙扣 + 增量改版 | **`PASS`** | 106.8 | 72->68mm, hole 3.0->3.5mm, label added, boardColor=white, DRC=0 |
| **N3** | 80×80mm 普通图转黑金沉金半调网点摆件 | **`PASS`** | 115.4 | dots_kept=3330, boardColor=black, DRC=0, audit_score=92.6 |
| **E1** | 异常自愈：125×90mm 超限+0.12mm细线+噪点自动修复 | **`PASS`** | 85.4 | initial_preflight_passed=False -> fixed=100.0×72.0mm, min_feature=0.15mm, DRC=0 |
| **E2** | 异常诊断：未闭合板框与缺失客户端环境精准拦截 | **`PASS`** | 23.0 | unclosed_outline_rejected=True, verify_overall=FAIL, missing_cli_caught=True (检测到未闭合板框线段（闭合环 0，未闭合段 1），无法通过制板外形校验。) |
| **N4** | 拓展工艺：80×50mm 0.8mm 赛博 FR-4 双面透光画 | **`PASS`** | 60.4 | thickness=0.8mm, boardColor=black, top/bot_solder_open=3/3, DRC=0 |
