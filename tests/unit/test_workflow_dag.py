"""Unit tests for the Executable Typed DAG Engine, 13.56MHz NFC Antenna, and NL Compiler."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from lceda_art2pcb.hardware.nfc_antenna import NfcAntennaSpec, generate_nfc_antenna_design
from lceda_art2pcb.web.app import create_app
from lceda_art2pcb.workflow import (
    build_flagship_templates,
    compile_nl_workflow_edit,
    execute_workflow_graph,
)


def test_nfc_13_56mhz_antenna_inductance_and_dual_keepouts() -> None:
    spec = NfcAntennaSpec(
        side="back",
        outer_width_mm=38.0,
        outer_height_mm=26.0,
        turns=7,
        trace_width_mm=0.35,
        spacing_mm=0.35,
        expose_gold_coil=True,
    )
    design = generate_nfc_antenna_design(56.0, 100.0, 560, 1000, 10.0, spec)
    assert 2.0 <= design.inductance_uh <= 3.5
    assert 12.0 <= design.resonant_mhz_50pf <= 16.0
    assert int((design.coil_copper_mask > 0).sum()) > 1000
    assert int((design.opposite_side_rf_keepout_mask > 0).sum()) > int(
        (design.coil_copper_mask > 0).sum()
    )
    assert len(design.pad_centers_mm) == 2


def test_dag_execution_templates_boolean_and_nl_compiler(tmp_path: Path) -> None:
    img = Image.new("RGB", (420, 560), (248, 248, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 220, 220, 520), fill=(18, 18, 22))
    draw.ellipse((240, 120, 360, 240), fill=(242, 72, 160))
    src = tmp_path / "dag_art.png"
    img.save(src)

    tpls = build_flagship_templates(front_path=str(src))
    nfc_graph = tpls["endfield_nfc_badge"]

    res = execute_workflow_graph(
        nfc_graph,
        repo_root=tmp_path,
        session_dir=tmp_path / "run_nfc",
        session_url_prefix="/sessions/run_nfc",
        ppmm=10.0,
        build_eprj3=False,
    )
    assert res["ok"] is True
    assert res["hardware_telemetry"] is not None
    assert res["hardware_telemetry"]["turns"] == 7
    assert 12.0 <= float(res["hardware_telemetry"]["resonant_mhz_50pf"]) <= 16.0
    assert "front_cutout" in res["layers"]
    assert "back_cutout" in res["layers"]
    assert any(t["preview_url"] for t in res["traces"])

    # Natural-language compiler: add gold text + invert B&W + remove NFC
    base_g = tpls["dual_enig_eyes"]
    g1, act1 = compile_nl_workflow_edit("加个背面 NFC 线圈并加沉金字 END-99", base_g)
    assert any(n.type == "nfc_coil" for n in g1.nodes)
    assert any(n.type == "text_mask" and n.params.get("text") == "END-99" for n in g1.nodes)
    assert len(act1) >= 2

    g2, _ = compile_nl_workflow_edit("去掉NFC", g1)
    assert not any(n.type == "nfc_coil" for n in g2.nodes)


def test_web_workflow_api_catalog_nl_and_run(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)

    r_cat = client.get("/api/workflow/catalog")
    assert r_cat.status_code == 200
    body = r_cat.json()
    assert body["ok"] is True
    assert len(body["nodes"]) >= 11
    assert "endfield_nfc_badge" in body["templates"]

    r_nl = client.post(
        "/api/workflow/nl_edit",
        json={
            "instruction": "加个背面 NFC 线圈",
            "graph": body["templates"]["dual_enig_eyes"],
        },
    )
    assert r_nl.status_code == 200
    assert any(n["type"] == "nfc_coil" for n in r_nl.json()["graph"]["nodes"])
