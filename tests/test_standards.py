"""Unit tests for Gate 1: ISO 262/273 standards and B-Rep bore auditing."""

from __future__ import annotations

from pathlib import Path

import pytest
from build123d import Align, Box, Cylinder, Pos

from headless_cad.builder import build_assembly
from headless_cad.schema import CadSpec, load_spec
from headless_cad.standards import (
    ISO_262_PREFERRED_THREADS,
    ISO_273_TABLE,
    get_hole_diameter,
    is_non_preferred_metric_thread,
    is_preferred_thread,
    match_standard_diameter,
)
from headless_cad.verify import (
    audit_brep_holes,
    check_standards_gate,
    extract_cylindrical_bores,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_SPEC_PATH = REPO_ROOT / "specs" / "example_bracket.yaml"


def test_iso_262_and_273_lookup_completeness() -> None:
    expected = ("M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12")
    assert ISO_262_PREFERRED_THREADS == expected
    for thread in expected:
        assert is_preferred_thread(thread)
        assert is_preferred_thread(thread.lower())
        row = ISO_273_TABLE[thread]
        assert get_hole_diameter(thread, "tapped") == row["tap_drill"]
        assert get_hole_diameter(thread, "clearance", "fine") == row["fine"]
        assert get_hole_diameter(thread, "clearance", "medium") == row["medium"]
        assert get_hole_diameter(thread, "clearance", "coarse") == row["coarse"]

    assert not is_preferred_thread("M7")
    assert is_non_preferred_metric_thread("M7")
    assert is_non_preferred_metric_thread("M9")
    assert match_standard_diameter(4.5)
    assert not match_standard_diameter(4.37)


def test_example_bracket_passes_gate1_with_fillet_ignored() -> None:
    spec = load_spec(EXAMPLE_SPEC_PATH)
    build_result = build_assembly(spec)
    gate = check_standards_gate(spec, build_result=build_result, strict=True)

    assert gate.passed is True
    assert gate.warning_count == 0
    assert gate.failure_count == 0

    bores = gate.metadata["detected_bores"]
    diameters = sorted(round(b["diameter"], 2) for b in bores)
    # 2x M4 medium (4.5), 1x M5 tap_drill (4.2), 1x M5 medium (5.5); 90-deg R2 fillet is ignored
    assert diameters == [4.2, 4.5, 4.5, 5.5]


def test_m7_non_preferred_thread_warns_default_and_fails_strict() -> None:
    spec = CadSpec.model_validate(
        {
            "project": "m7_test",
            "parts": [
                {
                    "name": "plate",
                    "type": "block",
                    "dimensions": {"width": 30.0, "depth": 30.0, "height": 6.0},
                    "holes": [
                        {
                            "id": "odd_tap",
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
    )
    build_result = build_assembly(spec)

    default_gate = check_standards_gate(spec, build_result=build_result, strict=False)
    assert default_gate.passed is True
    assert default_gate.warning_count == 1
    assert default_gate.failure_count == 0
    assert any(
        f.severity == "WARNING" and "M7" in f.message for f in default_gate.findings
    )

    strict_gate = check_standards_gate(spec, build_result=build_result, strict=True)
    assert strict_gate.passed is False
    assert strict_gate.failure_count >= 1
    assert any(f.severity == "FAIL" and "M7" in f.message for f in strict_gate.findings)


def test_non_standard_4_37mm_hole_fails_spec_and_brep_layers() -> None:
    # 1. Spec + built model failure
    spec = CadSpec.model_validate(
        {
            "project": "bad_bore_spec",
            "parts": [
                {
                    "name": "block_bad",
                    "type": "block",
                    "dimensions": {"width": 20.0, "depth": 20.0, "height": 8.0},
                    "holes": [
                        {
                            "id": "hallucinated_bore",
                            "face": "top",
                            "x": 10.0,
                            "y": 10.0,
                            "kind": "custom",
                            "diameter": 4.37,
                            "functional_bore": False,
                        }
                    ],
                }
            ],
            "assembly": [{"part": "block_bad"}],
        }
    )
    build_result = build_assembly(spec)
    gate = check_standards_gate(spec, build_result=build_result, strict=False)
    assert gate.passed is False
    assert gate.failure_count >= 2  # caught at both spec layer and B-Rep layer
    layers = {f.details.get("layer") for f in gate.findings if f.severity == "FAIL"}
    assert layers == {"spec", "brep"}

    # 2. Direct raw build123d solid B-Rep layer check (bypassing spec holes)
    raw_solid = Box(20.0, 20.0, 8.0, align=(Align.MIN, Align.MIN, Align.MIN)) - Cylinder(
        radius=4.37 / 2.0,
        height=12.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(10.0, 10.0, -2.0))
    bores = extract_cylindrical_bores(raw_solid, part_name="raw_solid")
    assert len(bores) == 1
    assert bores[0].diameter == pytest.approx(4.37, abs=1e-4)

    _, brep_findings = audit_brep_holes(raw_solid, part_name="raw_solid")
    assert len(brep_findings) == 1
    assert brep_findings[0].severity == "FAIL"
    assert "4.37" in brep_findings[0].message


def test_functional_bore_exempts_4_37mm_hole() -> None:
    spec = CadSpec.model_validate(
        {
            "project": "dowel_pin_bore",
            "parts": [
                {
                    "name": "pin_plate",
                    "type": "block",
                    "dimensions": {"width": 20.0, "depth": 20.0, "height": 8.0},
                    "holes": [
                        {
                            "id": "precision_dowel",
                            "face": "top",
                            "x": 10.0,
                            "y": 10.0,
                            "kind": "custom",
                            "diameter": 4.37,
                            "functional_bore": True,
                        }
                    ],
                }
            ],
            "assembly": [{"part": "pin_plate"}],
        }
    )
    build_result = build_assembly(spec)
    gate = check_standards_gate(spec, build_result=build_result, strict=True)
    assert gate.passed is True
    assert gate.failure_count == 0
