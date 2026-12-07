"""End-to-end strict CLI tests for examples/sheet_metal_bracket.py and examples/sensor_mount_3dp.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import ezdxf

REPO_ROOT = Path(__file__).resolve().parents[1]
SHEET_METAL_PY = REPO_ROOT / "examples" / "sheet_metal_bracket.py"
SENSOR_MOUNT_PY = REPO_ROOT / "examples" / "sensor_mount_3dp.py"


def _run_cad_run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from headless_cad.cli import main_run; sys.exit(main_run(sys.argv[1:]))",
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_sheet_metal_bracket_e2e_strict(tmp_path: Path) -> None:
    out_dir = tmp_path / "build_sm"
    proc = _run_cad_run(str(SHEET_METAL_PY), "--out", str(out_dir), "--strict")
    assert proc.returncode == 0, proc.stdout + proc.stderr

    for expected in (
        out_dir / "sheet_metal_bracket.step",
        out_dir / "sheet_metal_bracket.stl",
        out_dir / "sheet_metal_bracket.pdf",
        out_dir / "sheet_metal_bracket.svg",
        out_dir / "sheet_metal_bracket.dxf",
        out_dir / "preview.png",
        out_dir / "verification_report.json",
        out_dir / "parts" / "l_bracket.step",
        out_dir / "parts" / "l_bracket.stl",
        out_dir / "parts" / "l_bracket_flat.dxf",
    ):
        assert expected.exists(), f"Missing sheet-metal artifact: {expected}"
        assert expected.stat().st_size > 0

    report = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["gate1_standards"]["failure_count"] == 0
    assert report["gate1_standards"]["warning_count"] == 0
    assert report["gate2_interference"]["passed"] is True
    assert report["gate4_dfm"]["warning_count"] == 0
    assert len(report["gate1_standards"]["metadata"]["detected_bores"]) == 2
    assert len(report["gate1_standards"]["metadata"]["detected_slots"]) == 2
    sm_meta = report["gate4_dfm"]["metadata"]["parts"]["l_bracket"]
    assert sm_meta["brep_bends_count"] == 1
    assert sm_meta["declared_bends_count"] == 1

    pdf_bytes = (out_dir / "sheet_metal_bracket.pdf").read_bytes()
    assert b"/Count 2" in pdf_bytes
    svg_text = (out_dir / "sheet_metal_bracket.svg").read_text(encoding="utf-8")
    assert "ASSEMBLY (1/2)" in svg_text
    assert "l_bracket.S1" in svg_text
    assert "l_bracket.S2" in svg_text

    doc = ezdxf.readfile(str(out_dir / "parts" / "l_bracket_flat.dxf"))
    msp = list(doc.modelspace())
    circles = [e for e in msp if e.dxftype() == "CIRCLE" and e.dxf.layer == "CUT_OUTLINE"]
    polys = [e for e in msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT_OUTLINE"]
    bends = [e for e in msp if e.dxftype() == "LINE" and e.dxf.layer == "BEND_LINE"]
    texts = [e.dxf.text for e in msp if e.dxftype() == "TEXT"]
    assert len(circles) == 2
    assert len(polys) == 3  # 1 outer profile + 2 obround slots
    assert len(bends) == 1
    assert any("BA=" in t and "K=0.40" in t for t in texts)


def test_sensor_mount_3dp_skip_drawing_e2e_strict(tmp_path: Path) -> None:
    out_dir = tmp_path / "build_sensor"
    proc = _run_cad_run(
        str(SENSOR_MOUNT_PY), "--skip-drawing", "--out", str(out_dir), "--strict"
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    for expected in (
        out_dir / "sensor_mount_3dp.step",
        out_dir / "sensor_mount_3dp.stl",
        out_dir / "parts" / "sensor_mount.step",
        out_dir / "parts" / "sensor_mount.stl",
        out_dir / "preview.png",
        out_dir / "verification_report.json",
    ):
        assert expected.exists(), f"Missing sensor_mount artifact: {expected}"
        assert expected.stat().st_size > 0

    for skipped in (
        out_dir / "sensor_mount_3dp.pdf",
        out_dir / "sensor_mount_3dp.svg",
        out_dir / "sensor_mount_3dp.dxf",
    ):
        assert not skipped.exists()

    report = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["gate1_standards"]["failure_count"] == 0
    assert report["gate1_standards"]["warning_count"] == 0
    assert report["gate2_interference"]["passed"] is True
    assert "gate3_scan" not in report
    assert report["gate4_dfm"]["warning_count"] == 0
    assert len(report["gate1_standards"]["metadata"]["detected_bores"]) == 4
    assert len(report["gate1_standards"]["metadata"]["detected_slots"]) == 1
