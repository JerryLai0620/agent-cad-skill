"""End-to-end CLI and artifact verification tests for headless-cad."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import ezdxf
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_SPEC = REPO_ROOT / "specs" / "example_bracket.yaml"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "headless_cad.cli", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_e2e_example_bracket_exports_all_deliverables(tmp_path: Path) -> None:
    out_dir = tmp_path / "build"
    proc = _run_cli(str(EXAMPLE_SPEC), "--out", str(out_dir))

    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"

    step_file = out_dir / "example_bracket.step"
    stl_file = out_dir / "example_bracket.stl"
    svg_file = out_dir / "example_bracket.svg"
    pdf_file = out_dir / "example_bracket.pdf"
    dxf_file = out_dir / "example_bracket.dxf"
    report_file = out_dir / "verification_report.json"

    for artifact in (step_file, stl_file, svg_file, pdf_file, dxf_file, report_file):
        assert artifact.exists(), f"Missing output artifact: {artifact}"
        assert artifact.stat().st_size > 0, f"Empty output artifact: {artifact}"

    # Verify STEP header
    step_text = step_file.read_text(encoding="utf-8", errors="ignore")
    assert "ISO-10303-21" in step_text

    # Verify SVG is valid XML containing all 4 view labels
    svg_text = svg_file.read_text(encoding="utf-8")
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")
    for view_label in ("FRONT", "TOP", "RIGHT", "ISOMETRIC"):
        assert view_label in svg_text

    # Verify PDF header
    assert pdf_file.read_bytes().startswith(b"%PDF-")

    # Verify DXF parses cleanly and contains entities on VISIBLE layer
    doc = ezdxf.readfile(str(dxf_file))
    visible_entities = [
        e for e in doc.modelspace() if e.dxf.layer == "VISIBLE"
    ]
    assert len(visible_entities) > 0

    # Verify verification_report.json
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["gate1_standards"]["passed"] is True
    assert report["gate2_interference"]["passed"] is True


def test_e2e_blocks_manufacturing_export_on_interference(tmp_path: Path) -> None:
    raw = yaml.safe_load(EXAMPLE_SPEC.read_text(encoding="utf-8"))
    raw["assembly"][1]["position"] = [15.0, 6.0, 20.0]
    bad_spec = tmp_path / "colliding.yaml"
    bad_spec.write_text(yaml.safe_dump(raw), encoding="utf-8")

    out_dir = tmp_path / "out_fail"
    proc = _run_cli(str(bad_spec), "--out", str(out_dir))

    assert proc.returncode != 0
    assert "BUILD BLOCKED" in proc.stderr

    report_file = out_dir / "verification_report.json"
    assert report_file.exists()
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["gate2_interference"]["passed"] is False

    # Manufacturing outputs must NOT be released when gate fails
    for suffix in ("step", "stl", "svg", "pdf", "dxf"):
        assert not (out_dir / f"example_bracket.{suffix}").exists()


def test_e2e_strict_blocks_m7_while_default_warns_and_passes(tmp_path: Path) -> None:
    m7_spec = tmp_path / "m7_plate.yaml"
    m7_spec.write_text(
        yaml.safe_dump(
            {
                "project": "m7_plate",
                "revision": "0.1",
                "units": "mm",
                "parts": [
                    {
                        "name": "plate",
                        "type": "block",
                        "dimensions": {"width": 30.0, "depth": 30.0, "height": 6.0},
                        "holes": [
                            {
                                "id": "tap_m7",
                                "face": "top",
                                "x": 15.0,
                                "y": 15.0,
                                "kind": "tapped",
                                "thread": "M7",
                            }
                        ],
                    }
                ],
                "assembly": [{"part": "plate"}],
            }
        ),
        encoding="utf-8",
    )

    out_strict = tmp_path / "out_strict"
    proc_strict = _run_cli(str(m7_spec), "--out", str(out_strict), "--strict")
    assert proc_strict.returncode != 0
    strict_report = json.loads(
        (out_strict / "verification_report.json").read_text(encoding="utf-8")
    )
    assert strict_report["passed"] is False
    assert not (out_strict / "m7_plate.step").exists()

    out_default = tmp_path / "out_default"
    proc_default = _run_cli(str(m7_spec), "--out", str(out_default), "--no-dxf")
    assert proc_default.returncode == 0
    default_report = json.loads(
        (out_default / "verification_report.json").read_text(encoding="utf-8")
    )
    assert default_report["passed"] is True
    assert default_report["gate1_standards"]["warning_count"] == 1
    assert (out_default / "m7_plate.step").exists()
    assert not (out_default / "m7_plate.dxf").exists()
