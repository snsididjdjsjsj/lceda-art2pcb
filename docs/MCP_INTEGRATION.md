# LCEDA-Art2PCB MCP 与多宿主接入指南

`LCEDA-Art2PCB` 提供标准 **FastMCP (`stdio`)** 服务（内置 9 个工程级 Tools）以及标准 `SKILL.md`（[skills/lceda-art2pcb/SKILL.md](../skills/lceda-art2pcb/SKILL.md)），**无需魔改任何宿主内核**，即可直接接入：

- **DeepSeek Harness (DSH)**（通过 `@js2hou/dsh-mcp-manager`）
- **Antigravity / Claude Code / Cursor / Trae / Windsurf**
- 任意支持 MCP `stdio` 协议与多厂商大模型的 Agent 平台（`DeepSeek / Google / MiniMax / 阿里云 / 智谱`）

---

## 1. 标准 MCP 挂载配置（复制即用）

在你的 Agent 宿主 MCP 配置文件（如 `mcp_config.json` / `.dsh/mcp.json` / `.cursor/mcp.json`）中添加：

```json
{
  "mcpServers": {
    "lceda-art2pcb": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "d:/嘉立创比赛",
        "art2pcb",
        "mcp"
      ]
    }
  }
}
```

---

## 2. 暴露的 9 个标准 MCP Tools

| Tool 名称 | 核心职责 |
| :--- | :--- |
| `lceda_doctor` | 探测本机 `lceda-pro` 客户端路径、版本与桥接状态 |
| `list_craft_presets` | 查询 4 大内置工艺预设（黑金沉金 / 白油彩印 / 复古半调 / 赛博透光）与适用优惠券 |
| `preflight_check` | 100×100mm 免费券红线与 DFM 预检，支持自动等比缩放与参数修复 |
| `stylize_artwork` | 为繁碎彩色原图生成 PCB 三色版画语义减法提示词包，或直调 Gemini / ComfyUI 后端 |
| `preview_artwork` | 离线繁碎度诊断、分层、Rust `vtracer` 贝塞尔矢量化、4K 预览与真实毫米级线宽自检 |
| `build_pcb_project` | 端到端写入原生 `.eprj3`（含默认黑/白板色）、`format validate`、独立重开 `DRC=0` 与核对卡 |
| `modify_pcb_project` | 在原 `.eprj3` 上保留免费券/镜像约束执行增量改版并自动复验 `DRC=0` |
| `verify_pcb_project` | 对任意 `.eprj3` 运行格式校验 + 板框闭合门禁 + 独立 `--headless` 重开 `DRC` |
| `open_in_lceda` | 直接在用户桌面拉起嘉立创EDA专业版窗口展示生成的工程并支持实机画布截屏 |
