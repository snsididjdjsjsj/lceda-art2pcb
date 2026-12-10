"""Typed DAG Workflow Graph schemas for LCEDA-Art2PCB Studio & MCP Agent execution."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PortType = Literal["image", "mask", "stack", "hardware", "board", "pcb"]


class PortSpec(BaseModel):
    """Strongly typed input/output handle specification for a DAG node."""

    id: str
    label: str
    port_type: PortType
    required: bool = False


class NodeCatalogEntry(BaseModel):
    """Metadata describing an executable node type exposed to Studio UI & AI Agents."""

    type: str
    category: Literal["source", "base", "focal", "compose", "hardware", "output"]
    category_label: str
    title: str
    description: str
    inputs: list[PortSpec] = Field(default_factory=list)
    outputs: list[PortSpec] = Field(default_factory=list)
    default_params: dict[str, Any] = Field(default_factory=dict)


class WorkflowNode(BaseModel):
    """Single node instance in a user or AI-generated PCB workflow DAG."""

    id: str
    type: str
    label: str | None = None
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})
    params: dict[str, Any] = Field(default_factory=dict)


class WorkflowEdge(BaseModel):
    """Directed typed connection from an output port to an input port."""

    id: str
    source: str
    source_handle: str
    target: str
    target_handle: str


class WorkflowGraph(BaseModel):
    """Complete serializable `.art2pcb.json` workflow recipe."""

    id: str = "custom_workflow"
    name: str = "自定义 PCB 艺术工作流"
    description: str = ""
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)


class NodeRunTrace(BaseModel):
    """Execution telemetry and live intermediate preview URL for one executed node."""

    node_id: str
    node_type: str
    status: Literal["ok", "cached", "skipped", "error"] = "ok"
    duration_ms: float = 0.0
    cached: bool = False
    preview_url: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
