"""Extensible Plugin & Pipeline Registry for LCEDA-Art2PCB Studio.

Provides a unified, data-driven registry for:
- Craft Plugins (black_gold_enig, white_color_silk, cyber_translucent, halftone_retro, ...)
- AI Stylizer / Generator Providers (host_agent, gemini, comfyui_novel_studio, ...)
- Hardware & Post-Process Add-on Modules (order_id_guard, centroid_lanyard, back_nameplate,
  plus Phase 2B extension slots like nfc_ntag215_coil & backlit_led_pad)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from lceda_art2pcb.domain.presets import list_presets
from lceda_art2pcb.stylize import ComfyUINovelStudioProvider


@dataclass(frozen=True)
class PluginDescriptor:
    """Declarative metadata for any pluggable stage or hardware add-on."""

    id: str
    kind: str  # "craft" | "ai_provider" | "addon"
    name: str
    tagline: str
    version: str
    status: str  # "active" | "available" | "planned"
    configurable_params: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


def get_plugin_registry_snapshot() -> dict[str, Any]:
    """Return full live plugin & pipeline registry for Web Studio, CLI, and MCP."""
    crafts = [
        PluginDescriptor(
            id=p.id.value,
            kind="craft",
            name=p.name_zh,
            tagline=p.description,
            version="1.3.0",
            status="active",
            configurable_params=[
                "min_feature_mm",
                "width_mm",
                "height_mm",
                "corner_radius_mm",
                "thickness_mm",
            ],
            meta={
                "solder_mask_color": p.solder_mask_color,
                "silkscreen_color": p.silkscreen_color,
                "surface_finish": p.surface_finish,
                "recommended_thickness_mm": p.recommended_thickness_mm,
                "uses_color_silkscreen": p.uses_color_silkscreen,
                "recommended_coupons": p.recommended_coupons,
            },
        )
        for p in list_presets()
    ]

    comfy_online = ComfyUINovelStudioProvider().check_available()
    providers = [
        PluginDescriptor(
            id="host_agent",
            kind="ai_provider",
            name="宿主 Agent / Nano Banana 3",
            tagline="零外部密钥，输出结构化 PCB 工艺约束任务包与 400% 视觉质检标准",
            version="1.3.0",
            status="active",
            configurable_params=["mode", "syntax", "subject", "extra_instructions"],
            meta={"supports_generate": True, "supports_edit": True, "online": True},
        ),
        PluginDescriptor(
            id="comfyui_novel_studio",
            kind="ai_provider",
            name="ComfyUI Novel Studio（本地松耦合）",
            tagline="直连本机 127.0.0.1:8188 NovelAI V4.5/V5 工作流，严格隔离凭证",
            version="1.3.0",
            status="active" if comfy_online else "available",
            configurable_params=["mode", "syntax", "subject"],
            meta={"endpoint": "http://127.0.0.1:8188", "online": comfy_online},
        ),
        PluginDescriptor(
            id="gemini",
            kind="ai_provider",
            name="Google Gemini Image API",
            tagline="通过环境变量 GEMINI_API_KEY 直调多模态保真重绘与文生图",
            version="1.2.0",
            status="available",
            configurable_params=["mode", "subject", "extra_instructions"],
            meta={"env_key": "GEMINI_API_KEY", "online": False},
        ),
    ]

    addons = [
        PluginDescriptor(
            id="jlc_order_id_guard",
            kind="addon",
            name="嘉立创客编安全区避让（JLCJLCJLCJLC）",
            tagline="在 2D 印前画布实时标示 7×2mm 客编落点，防止厂编打在角色面部",
            version="1.0.0",
            status="active",
            configurable_params=["order_id_corner", "show_order_id"],
            meta={"footprint_mm": [7.0, 2.0]},
        ),
        PluginDescriptor(
            id="lanyard_centroid_drill",
            kind="addon",
            name="质心防歪挂孔钻孔器",
            tagline="自动计算异形/矩形板卡物理质心 X 轴并在安全边距处生成 Layer 11 槽孔",
            version="1.2.0",
            status="active",
            configurable_params=["add_lanyard_hole", "hole_diameter_mm"],
            meta={"layer_id": 11},
        ),
        PluginDescriptor(
            id="back_silk_nameplate",
            kind="addon",
            name="背面矢量铭牌与镜像引擎",
            tagline="自动对底面执行单次生产镜像，并支持自定义丝印编号与署名",
            version="1.2.0",
            status="active",
            configurable_params=["back_label_text"],
            meta={"layer_id": 4},
        ),
        PluginDescriptor(
            id="nfc_ntag215_coil",
            kind="addon",
            name="NFC 13.56MHz 互动名片线圈（扩展槽）",
            tagline="自动布放 13.56MHz 天线线圈 + 立创 NTAG215 封装并自动挖空正面避让铜皮",
            version="0.1.0-preview",
            status="planned",
            configurable_params=["nfc_uri", "coil_zone"],
            meta={"phase": "phase2b", "lcsc_part": "NTAG215"},
        ),
        PluginDescriptor(
            id="backlit_led_pad",
            kind="addon",
            name="0.8mm 透光板贴片 LED 供电接口（扩展槽）",
            tagline="为赛博透光工艺预留 Type-C 供电焊盘与 0603 侧发光 LED 阵列",
            version="0.1.0-preview",
            status="planned",
            configurable_params=["led_count", "usb_edge"],
            meta={"phase": "phase2b"},
        ),
    ]

    pipeline_stages = [
        {
            "id": "ingest",
            "index": 1,
            "name": "素材接入与复杂度体检",
            "engine": "OpenCV / Rembg / Complexity Router",
            "description": "检测原图属于干净三色主稿还是繁碎厚涂彩图，自动推荐是否进入 AI 减法重绘",
        },
        {
            "id": "stylize",
            "index": 2,
            "name": "AI 工艺约束重绘 / 文生图",
            "engine": "3-Skill Prompt Compiler (NovelAI V5 / Multimodal)",
            "description": "强制锁定 0.18mm 线宽红线、零渐变色阶与防羽毛幻觉约束",
        },
        {
            "id": "layer_split",
            "index": 3,
            "name": "物理分色与 DFM 净化",
            "engine": "Perceptual Lab Split + DistanceTransform Audit",
            "description": "分离阻焊、ENIG 沉金开窗、白油丝印与透光窗口，实时输出细线风险热力图",
        },
        {
            "id": "vectorize",
            "index": 4,
            "name": "三次贝塞尔矢量化",
            "engine": "Rust visioncortex/vtracer + Shapely CW/CCW",
            "description": "亚 10 微米弦误差样条拟合，自动处理外环顺时针/内孔逆时针绕向与孤岛保留",
        },
        {
            "id": "native_build",
            "index": 5,
            "name": "原生 .eprj3 构建与 DRC 复验",
            "engine": "JLCEDA Pro V4 CLI Headless Bridge",
            "description": "420KB 动态分批写入、黑/白油板厚注入、format validate 与独立重开 DRC=0",
        },
    ]

    return {
        "crafts": [asdict(c) for c in crafts],
        "ai_providers": [asdict(p) for p in providers],
        "addons": [asdict(a) for a in addons],
        "pipeline_stages": pipeline_stages,
    }
