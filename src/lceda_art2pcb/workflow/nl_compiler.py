"""Natural-language workflow graph compiler (zero-API deterministic + optional LLM upgrade).

Allows users or AI agents to type Chinese/English design intents (e.g.
"加一个背面 NFC 碰一碰线圈", "正面加沉金字 END-01", "暗部调浅到 45", "黑白反相")
and automatically mutate the live typed DAG nodes and connections.
"""

from __future__ import annotations

import copy
import re
import uuid

from lceda_art2pcb.workflow.schema import WorkflowEdge, WorkflowGraph, WorkflowNode
from lceda_art2pcb.workflow.templates import build_flagship_templates


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:5]}"


def compile_nl_workflow_edit(
    instruction: str,
    graph: WorkflowGraph,
    *,
    front_path: str = "assets/demos/demo_endfield_vertical.jpg",
    back_path: str | None = None,
) -> tuple[WorkflowGraph, list[str]]:
    """Apply natural-language structural mutations to a WorkflowGraph deterministically."""
    text = instruction.strip()
    low = text.lower()
    actions: list[str] = []

    # 1) Full template switching intents
    if any(k in low for k in ("透光", "translucent", "0.8")):
        tpl = build_flagship_templates(front_path, back_path)["cyber_translucent_stand"]
        return tpl, ["已切换至「0.8mm 赛博透光立牌」工作流模板"]
    if any(k in low for k in ("彩印", "白油", "挂件", "keychain")):
        tpl = build_flagship_templates(front_path, back_path)["color_silk_keychain"]
        return tpl, ["已切换至「白油彩印异形挂件」工作流模板"]
    if "工牌" in text and "nfc" in low:
        tpl = build_flagship_templates(front_path, back_path)["endfield_nfc_badge"]
        return tpl, ["已切换至「终末地 NFC 碰一碰互动工牌」工作流模板"]

    g = copy.deepcopy(graph)
    board_node = next((n for n in g.nodes if n.type == "board_spec"), None)
    out_node = next((n for n in g.nodes if n.type == "pcb_output"), None)
    front_comp = next((n for n in g.nodes if n.type == "layer_composer"), None)

    # 2) Add / remove real 13.56MHz NFC coil hardware node
    if any(k in low for k in ("去掉nfc", "删除nfc", "移除nfc", "remove nfc", "不要nfc")):
        nfc_ids = {n.id for n in g.nodes if n.type == "nfc_coil"}
        if nfc_ids:
            g.nodes = [n for n in g.nodes if n.id not in nfc_ids]
            g.edges = [e for e in g.edges if e.source not in nfc_ids and e.target not in nfc_ids]
            actions.append("已移除 NFC 13.56MHz 硬件线圈节点")
    elif any(k in low for k in ("nfc", "碰一碰", "线圈", "ntag")):
        existing_nfc = next((n for n in g.nodes if n.type == "nfc_coil"), None)
        if existing_nfc is None and board_node and out_node:
            nid = _uid("n_nfc")
            g.nodes.append(
                WorkflowNode(
                    id=nid,
                    type="nfc_coil",
                    label="背面 NFC 13.56MHz",
                    position={
                        "x": out_node.position.get("x", 1100) - 340,
                        "y": out_node.position.get("y", 200) + 230,
                    },
                    params={
                        "side": "back",
                        "cx_norm": 0.5,
                        "cy_norm": 0.70,
                        "outer_width_mm": 38.0,
                        "outer_height_mm": 26.0,
                        "turns": 7,
                        "trace_width_mm": 0.35,
                        "spacing_mm": 0.35,
                        "expose_gold_coil": "藏" not in text,
                    },
                )
            )
            g.edges.append(
                WorkflowEdge(
                    id=_uid("e"),
                    source=board_node.id,
                    source_handle="board",
                    target=nid,
                    target_handle="board",
                )
            )
            g.edges = [
                e
                for e in g.edges
                if not (e.target == out_node.id and e.target_handle == "hardware")
            ]
            g.edges.append(
                WorkflowEdge(
                    id=_uid("e"),
                    source=nid,
                    source_handle="hardware",
                    target=out_node.id,
                    target_handle="hardware",
                )
            )
            actions.append("已接入「NFC 13.56MHz 线圈」硬件节点并连接至输出端")
        elif existing_nfc is not None:
            if "不露金" in text or "盖黑油" in text:
                existing_nfc.params["expose_gold_coil"] = False
                actions.append("已将 NFC 线圈设为盖黑油隐藏模式（仅 SMD 焊盘露金）")
            else:
                existing_nfc.params["expose_gold_coil"] = True
                actions.append("已将 NFC 线圈设为露沉金赛博风格")

    # 3) Add custom typography mask node (e.g. "加沉金字 NO.02" / "竖排文字 ENDFIELD")
    txt_match = re.search(
        r"(?:沉金字|竖排文字|竖排字|文字|加字|编号|标题|字)"
        r"[\s:：\"'「『]*([A-Za-z0-9_\-\.\u4e00-\u9fa5]{1,18})[\"'」』]?",
        text,
    )
    has_txt_kw = any(k in text for k in ("文字", "加字", "编号", "沉金字", "竖排"))
    if has_txt_kw and board_node and front_comp:
        label_val = txt_match.group(1) if txt_match else "NO.01"
        if label_val in ("沉金", "竖排", "文字", "编号", "一个", "个"):
            label_val = "END-01"
        is_vert = "竖" in text
        tid = _uid("n_txt")
        g.nodes.append(
            WorkflowNode(
                id=tid,
                type="text_mask",
                label=f"沉金字 {label_val}",
                position={
                    "x": front_comp.position.get("x", 900) - 480,
                    "y": front_comp.position.get("y", 140) + 280,
                },
                params={
                    "text": label_val,
                    "x_norm": 0.14 if is_vert else 0.5,
                    "y_norm": 0.36 if is_vert else 0.89,
                    "font_size_mm": 6.5,
                    "vertical": is_vert,
                },
            )
        )
        g.edges.append(
            WorkflowEdge(
                id=_uid("e"),
                source=board_node.id,
                source_handle="board",
                target=tid,
                target_handle="board",
            )
        )
        existing_gold_edge = next(
            (e for e in g.edges if e.target == front_comp.id and e.target_handle == "gold_mask"),
            None,
        )
        if existing_gold_edge is not None:
            bid = _uid("n_or")
            g.nodes.append(
                WorkflowNode(
                    id=bid,
                    type="mask_boolean",
                    label="沉金并集",
                    position={
                        "x": front_comp.position.get("x", 900) - 230,
                        "y": front_comp.position.get("y", 140) + 180,
                    },
                    params={"op": "OR"},
                )
            )
            g.edges.remove(existing_gold_edge)
            g.edges.extend(
                [
                    WorkflowEdge(
                        id=_uid("e"),
                        source=existing_gold_edge.source,
                        source_handle=existing_gold_edge.source_handle,
                        target=bid,
                        target_handle="a",
                    ),
                    WorkflowEdge(
                        id=_uid("e"),
                        source=tid,
                        source_handle="mask",
                        target=bid,
                        target_handle="b",
                    ),
                    WorkflowEdge(
                        id=_uid("e"),
                        source=bid,
                        source_handle="mask",
                        target=front_comp.id,
                        target_handle="gold_mask",
                    ),
                ]
            )
        else:
            g.edges.append(
                WorkflowEdge(
                    id=_uid("e"),
                    source=tid,
                    source_handle="mask",
                    target=front_comp.id,
                    target_handle="gold_mask",
                )
            )
        dir_tag = "竖排" if is_vert else "横排"
        actions.append(f"已添加{dir_tag}沉金文字节点「{label_val}」并并入沉金层")

    # 4) Add / remove industrial corner frame
    if any(k in text for k in ("去掉边框", "移除边框", "不要金框")):
        f_ids = {n.id for n in g.nodes if n.type == "frame_mask"}
        if f_ids:
            g.nodes = [n for n in g.nodes if n.id not in f_ids]
            g.edges = [e for e in g.edges if e.source not in f_ids and e.target not in f_ids]
            actions.append("已移除工业角标边框节点")
    elif any(k in text for k in ("工业边框", "金框", "角标")) and board_node and front_comp:
        if not any(n.type == "frame_mask" for n in g.nodes):
            fid = _uid("n_frame")
            g.nodes.append(
                WorkflowNode(
                    id=fid,
                    type="frame_mask",
                    position={
                        "x": front_comp.position.get("x", 900) - 460,
                        "y": front_comp.position.get("y", 140) + 190,
                    },
                    params={},
                )
            )
            g.edges.append(
                WorkflowEdge(
                    id=_uid("e"),
                    source=board_node.id,
                    source_handle="board",
                    target=fid,
                    target_handle="board",
                )
            )
            existing_gold_edge = next(
                (
                    e
                    for e in g.edges
                    if e.target == front_comp.id and e.target_handle == "gold_mask"
                ),
                None,
            )
            if existing_gold_edge:
                bid = _uid("n_or")
                g.nodes.append(
                    WorkflowNode(
                        id=bid,
                        type="mask_boolean",
                        label="并入工业金框",
                        position={
                            "x": front_comp.position.get("x", 900) - 220,
                            "y": front_comp.position.get("y", 140) + 160,
                        },
                        params={"op": "OR"},
                    )
                )
                g.edges.remove(existing_gold_edge)
                g.edges.extend(
                    [
                        WorkflowEdge(
                            id=_uid("e"),
                            source=existing_gold_edge.source,
                            source_handle=existing_gold_edge.source_handle,
                            target=bid,
                            target_handle="a",
                        ),
                        WorkflowEdge(
                            id=_uid("e"),
                            source=fid,
                            source_handle="mask",
                            target=bid,
                            target_handle="b",
                        ),
                        WorkflowEdge(
                            id=_uid("e"),
                            source=bid,
                            source_handle="mask",
                            target=front_comp.id,
                            target_handle="gold_mask",
                        ),
                    ]
                )
            else:
                g.edges.append(
                    WorkflowEdge(
                        id=_uid("e"),
                        source=fid,
                        source_handle="mask",
                        target=front_comp.id,
                        target_handle="gold_mask",
                    )
                )
            actions.append("已添加「工业角标边框」节点并并入沉金开窗")

    # 5) Shadow depth numeric tuning
    sh_match = re.search(r"(?:暗部|压黑|阴影)[^\d]{0,6}(\d{1,3})", text)
    if sh_match or "暗部调浅" in text or "纯线稿" in text:
        val = int(sh_match.group(1)) if sh_match else (0 if "纯线稿" in text else 42)
        val = max(0, min(115, val))
        for n in g.nodes:
            if n.type == "shadow_extract":
                n.params["shadow_depth"] = val
        actions.append(f"已将暗部压黑节点阈值调整为 {val}")

    # 6) Invert B&W toggle
    if "反相" in text or "黑底白线" in text:
        invert_val = not ("取消反相" in text or "白底黑线" in text)
        for n in g.nodes:
            if n.type == "layer_composer":
                n.params["invert_bw"] = invert_val
        actions.append("已开启黑白反相（酷黑底白线）" if invert_val else "已恢复白底黑线")

    # 7) Lanyard hole toggle
    if "挂孔" in text and board_node:
        enable_hole = not ("去挂孔" in text or "不要挂孔" in text or "取消挂孔" in text)
        board_node.params["add_lanyard_hole"] = enable_hole
        actions.append("已开启顶部质心防歪挂孔" if enable_hole else "已关闭挂孔")

    if not actions:
        actions.append(
            "未命中结构关键词（支持：加 NFC / 加沉金字 / 加工业边框 / 暗部调浅 / 反相 / 切换模板）"
        )

    return g, actions
