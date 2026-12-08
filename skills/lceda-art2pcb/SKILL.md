---
name: lceda-art2pcb
description: 面向零基础用户的嘉立创EDA专业版原生电路板艺术画自动化设计与校验工作流。基于 lceda-pro CLI、.eprj3 格式校验与原生 DRC 闭环，支持黑金沉金、白油彩印、半调网点与异形挂件的生成、异常自愈与增量改版。
---

# LCEDA-Art2PCB Agent Skill

## 核心约束

1. **先探测、再预检、后写入**：执行任何工程写入前，必须先运行 `art2pcb doctor` 验证本机 `lceda-pro` 版本与桥接状态，并通过 `preflight` 冻结 `DesignSpec`。
2. **禁止跳过免费券与 DFM 门禁**：免费券模式下尺寸必须满足 `<= 100.0 × 100.0 mm`；遇到超尺寸、超细噪点或非闭合板框时，必须显式报告原因并执行自动修复，严禁伪造通过结果。
3. **强制双重原生验收**：
   - 写入 `.epcb2` 后必须调用 `lceda-pro format validate` 确认 0 error；
   - 保存关闭后必须通过独立 `--headless` 会话重开 `.eprj3`，执行原生 `pcb_Drc` 检查并确认 `error_count == 0`。
4. **会话资源必清理**：每次打开的 `--headless` 会话必须在结束或异常时调用 `session close --destroy`，避免残留后台编辑器进程。

## 标准工作流（Plan → Build → Verify）

1. `art2pcb doctor`：检查本机 `lceda-pro` 可执行文件、版本及桥接状态。
2. `art2pcb presets`：根据用户意图选择工艺预设（`black_gold_enig` / `white_color_silk` / `halftone_retro`）。
3. `art2pcb preflight`：校验输入尺寸、工艺边界与免费券合规项；若触发告警，应用自动修复并二次预检。
4. `art2pcb build`：执行图像分层、矢量化、`.eprj3` 写入、`format validate`、独立重开 `pcb_Drc` 与物理预览渲染，输出交付 ZIP 与 `README_下单核对卡.md`。
