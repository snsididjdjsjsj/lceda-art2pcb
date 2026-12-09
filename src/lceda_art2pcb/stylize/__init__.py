"""Pluggable AI PCB stylization stage (prompt engineering + multi-backend providers)."""

from .prompts import PcbStylizeBrief, build_pcb_stylize_prompt
from .providers import (
    ComfyUINovelStudioProvider,
    GeminiImageProvider,
    HostAgentPromptProvider,
    StylizeResult,
    get_stylizer_provider,
)

__all__ = [
    "ComfyUINovelStudioProvider",
    "GeminiImageProvider",
    "HostAgentPromptProvider",
    "PcbStylizeBrief",
    "StylizeResult",
    "build_pcb_stylize_prompt",
    "get_stylizer_provider",
]
