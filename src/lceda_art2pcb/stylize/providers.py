"""Pluggable AI stylization provider interfaces (Host Agent, Gemini/Nano Banana, ComfyUI)."""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from lceda_art2pcb.stylize.prompts import PcbStylizeBrief


@dataclass
class StylizeResult:
    """Outcome of a stylization request (either generated image or host-agent handoff brief)."""

    provider: str
    status: str  # "completed" | "handoff_required" | "failed"
    output_image: Path | None = None
    prompt_file: Path | None = None
    message: str = ""
    metadata: dict[str, str | int | float] = field(default_factory=dict)


class StylizerProvider(Protocol):
    """Unified contract for pluggable AI image-generation & editing backends."""

    name: str

    def stylize(
        self,
        source_image: Path | None,
        brief: PcbStylizeBrief,
        output_path: Path,
    ) -> StylizeResult: ...


class HostAgentPromptProvider:
    """Zero-API-key handoff provider for AI Agents with native image generation (e.g. Nano Banana).

    Writes a machine-readable brief JSON next to `output_path` so the calling Agent (Antigravity
    `image-generator`, DSH, Claude/Cursor plugins) can execute image editing directly and pass
    the generated 3-tone master straight into `art2pcb preview` / `art2pcb build`.
    """

    name = "host_agent"

    def stylize(
        self,
        source_image: Path | None,
        brief: PcbStylizeBrief,
        output_path: Path,
    ) -> StylizeResult:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        brief_path = output_path.with_suffix(".stylize_brief.json")
        payload = {
            "provider": self.name,
            "mode": brief.mode,
            "syntax": brief.syntax,
            "source_image": str(source_image.resolve()) if source_image is not None else None,
            "target_output_image": str(output_path.resolve()),
            "preset_id": brief.preset_id.value,
            "board_mm": [brief.board_width_mm, brief.board_height_mm],
            "aspect_ratio": brief.aspect_ratio_hint,
            "min_printable_line_mm": brief.min_printable_line_mm,
            "prompt": brief.prompt,
            "character_prompt": brief.character_prompt,
            "undesired_content": brief.undesired_content,
            "negative_constraints": brief.negative_constraints,
        }
        brief_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        mode_label = "文生图" if brief.mode == "generate" else "图生图重绘"
        return StylizeResult(
            provider=self.name,
            status="handoff_required",
            output_image=None,
            prompt_file=brief_path,
            message=(
                f"已生成面向 PCB 制板工艺的 AI {mode_label}任务包（语法: {brief.syntax}），"
                "请由宿主 Agent（如 Antigravity Nano Banana 3 或 ComfyUI NovelAI V5）"
                "执行生图并输出到目标路径，随后直接送入零损矢量分色引擎。"
            ),
        )


class GeminiImageProvider:
    """Direct Google Gemini / Nano Banana image-editing provider via `GEMINI_API_KEY` env var."""

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = "gemini-2.5-flash-image-preview",
    ) -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        self.model = model

    def stylize(
        self,
        source_image: Path | None,
        brief: PcbStylizeBrief,
        output_path: Path,
    ) -> StylizeResult:
        if not self.api_key:
            return StylizeResult(
                provider=self.name,
                status="failed",
                message="未检测到 GEMINI_API_KEY 环境变量，请配置后重试或改用 host_agent 模式。",
            )

        parts: list[dict[str, object]] = [{"text": brief.prompt}]
        if source_image is not None:
            mime = "image/png" if source_image.suffix.lower() == ".png" else "image/jpeg"
            b64_img = base64.b64encode(source_image.read_bytes()).decode("ascii")
            parts.append({"inline_data": {"mime_type": mime, "data": b64_img}})
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        }
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            return StylizeResult(
                provider=self.name,
                status="failed",
                message=f"Gemini 图像接口调用失败: {exc}",
            )

        for cand in data.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(base64.b64decode(inline["data"]))
                    return StylizeResult(
                        provider=self.name,
                        status="completed",
                        output_image=output_path,
                        message=f"已通过 {self.model} 生成 PCB 专用三色版画稿。",
                        metadata={"model": self.model},
                    )
        return StylizeResult(
            provider=self.name,
            status="failed",
            message="Gemini 响应中未包含生成的图像数据。",
        )


class ComfyUINovelStudioProvider:
    """Loose localhost HTTP bridge to user's ComfyUI Novel Studio (never reads credentials)."""

    name = "comfyui_novel_studio"

    def __init__(self, base_url: str = "http://127.0.0.1:8188") -> None:
        self.base_url = base_url.rstrip("/")

    def check_available(self) -> bool:
        try:
            with urllib.request.urlopen(
                f"{self.base_url}/nai-simple/studio/status", timeout=2.0
            ) as resp:
                return resp.status == 200
        except Exception:
            return False

    def stylize(
        self,
        source_image: Path | None,
        brief: PcbStylizeBrief,
        output_path: Path,
    ) -> StylizeResult:
        if not self.check_available():
            return StylizeResult(
                provider=self.name,
                status="failed",
                message=(
                    f"未检测到本机运行中的 ComfyUI Novel Studio ({self.base_url})，"
                    "可启动 ComfyUI 或切换至 host_agent / gemini 后端。"
                ),
            )
        # Emit handoff brief alongside status confirmation for Phase 2 deep workflow trigger.
        fallback = HostAgentPromptProvider().stylize(source_image, brief, output_path)
        fallback.provider = self.name
        fallback.message = (
            "已检测到本机 ComfyUI Novel Studio 在线，已导出含 NovelAI V5 语法字段的 PCB 任务包。"
        )
        return fallback


def get_stylizer_provider(name: str = "host_agent") -> StylizerProvider:
    """Factory for pluggable AI PCB stylization backends."""
    key = name.strip().lower()
    if key == "gemini":
        return GeminiImageProvider()
    if key in ("comfyui", "comfyui_novel_studio", "novel_studio"):
        return ComfyUINovelStudioProvider()
    return HostAgentPromptProvider()
