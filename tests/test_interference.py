"""Unit tests for Gate 2: OCCT broad/narrow-phase interference checking."""

from __future__ import annotations

from pathlib import Path

import pytest
from build123d import Align, Box, Pos

from headless_cad.builder import PlacedPart, build_assembly
from headless_cad.schema import AssemblyItem, PartDimensions, PartSpec, load_spec
from headless_cad.verify import check_interference_gate

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_SPEC_PATH = REPO_ROOT / "specs" / "example_bracket.yaml"


def test_example_bracket_assembly_passes_interference_gate() -> None:
    spec = load_spec(EXAMPLE_SPEC_PATH)
    build_result = build_assembly(spec)
    gate = check_interference_gate(build_result.placed_parts)

    assert gate.passed is True
    assert gate.failure_count == 0
    assert gate.metadata["issues"] == []


def test_non_overlapping_parts_culled_in_broad_phase() -> None:
    dummy_spec = PartSpec(
        name="cube",
        type="block",
        dimensions=PartDimensions(width=10.0, depth=10.0, height=10.0),
    )
    cube_a = Box(10.0, 10.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN))
    cube_b = Box(10.0, 10.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN)).moved(
        Pos(25.0, 0.0, 0.0)
    )
    placed = [
        PlacedPart("cube_a", "cube", dummy_spec, AssemblyItem(part="cube"), cube_a),
        PlacedPart(
            "cube_b",
            "cube",
            dummy_spec,
            AssemblyItem(part="cube", position=(25.0, 0.0, 0.0)),
            cube_b,
        ),
    ]
    gate = check_interference_gate(placed)
    assert gate.passed is True
    assert gate.metadata["broad_phase_skipped"] == 1
    assert gate.metadata["narrow_phase_checked"] == 0


def test_overlapping_cubes_report_exact_volume_and_center() -> None:
    dummy_spec = PartSpec(
        name="cube",
        type="block",
        dimensions=PartDimensions(width=10.0, depth=10.0, height=10.0),
    )
    cube_a = Box(10.0, 10.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN))
    cube_b = Box(10.0, 10.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN)).moved(
        Pos(5.0, 0.0, 0.0)
    )
    placed = [
        PlacedPart("cube_a", "cube", dummy_spec, AssemblyItem(part="cube"), cube_a),
        PlacedPart(
            "cube_b",
            "cube",
            dummy_spec,
            AssemblyItem(part="cube", position=(5.0, 0.0, 0.0)),
            cube_b,
        ),
    ]
    gate = check_interference_gate(placed)
    assert gate.passed is False
    assert gate.failure_count == 1
    issue = gate.metadata["issues"][0]
    assert issue["part_a"] == "cube_a"
    assert issue["part_b"] == "cube_b"
    assert issue["volume_mm3"] == pytest.approx(500.0, rel=1e-3)
    assert issue["center"] == pytest.approx((7.5, 5.0, 5.0), abs=1e-2)


@pytest.mark.parametrize(
    "y_pos, expected_min_vol",
    [
        # 2 mm penetration into vertical wall (Y in [4, 6])
        (12.0, 1100.0),
        # Draft spec coordinate [15, 6, 20] puts spacer across Y in [-2, 6] (full wall overlap)
        (6.0, 3400.0),
    ],
)
def test_example_bracket_interference_caught_when_spacer_shifted(
    y_pos: float, expected_min_vol: float
) -> None:
    spec = load_spec(EXAMPLE_SPEC_PATH)
    spec.assembly[1].position = (15.0, y_pos, 20.0)

    build_result = build_assembly(spec)
    gate = check_interference_gate(build_result.placed_parts)

    assert gate.passed is False
    assert gate.failure_count == 1
    issue = gate.metadata["issues"][0]
    assert {issue["part_a"], issue["part_b"]} == {"base_bracket", "mating_spacer"}
    assert issue["volume_mm3"] > expected_min_vol
    cx, cy, cz = issue["center"]
    assert 15.0 <= cx <= 45.0
    assert 0.0 <= cy <= 6.0
    assert 20.0 <= cz <= 40.0
