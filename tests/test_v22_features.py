"""Tests for v0.2.2 features: connectivity, .step scans, slots, oversize, --skip-drawing, pcb_enclosure."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from build123d import Align, Box, Cylinder, Part, Pos

from headless_cad.design_api import (
    ContactZone,
    DesignBundle,
    load_design_module,
    make_obround_slot,
)
from headless_cad.scan_verify import check_scan_clearance_gate, inspect_scan
from headless_cad.standards import (
    get_hole_diameter,
    get_process_clearance_diameter,
)
from headless_cad.verify import (
    extract_obround_slots,
    run_bundle_verification,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TRIAL_BOARD_STEP = REPO_ROOT / "examples" / "scans" / "trial_board.step"
ENGINE_MOUNT_PY = REPO_ROOT / "examples" / "engine_mount_pair.py"
PCB_ENCLOSURE_PY = REPO_ROOT / "examples" / "pcb_enclosure.py"


def test_disconnected_solid_fails_with_bboxes_and_allow_override() -> None:
    s1 = Box(20.0, 20.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN))
    s2 = Box(20.0, 20.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN)).moved(
        Pos(0.0, 45.0, 0.0)
    )
    floating_part = Part([s1.solid(), s2.solid()])

    bundle = DesignBundle(project="disconnected_test", parts={"bracket": floating_part})
    report = run_bundle_verification(bundle)
    assert report.passed is False
    codes = [f.details.get("code") for f in report.gate1_standards.findings]
    assert "ERR_DISCONNECTED_SOLID" in codes
    finding = next(
        f
        for f in report.gate1_standards.findings
        if f.details.get("code") == "ERR_DISCONNECTED_SOLID"
    )
    assert finding.details["solid_count"] == 2
    assert finding.details["min_gap_mm"] == pytest.approx(25.0, abs=1e-2)
    assert len(finding.details["solid_bboxes"]) == 2

    # Explicit opt-out allows intentional multi-body parts
    bundle_allowed = DesignBundle(
        project="multi_allowed",
        parts={"bracket": floating_part},
        allow_multi_solid_parts={"bracket"},
    )
    report_ok = run_bundle_verification(bundle_allowed)
    assert report_ok.passed is True


def test_engine_mount_pair_is_single_connected_solid_and_projects_bsplines(
    tmp_path: Path,
) -> None:
    bundle = load_design_module(ENGINE_MOUNT_PY)
    for name, part in bundle.parts.items():
        solids = list(part.solids())
        assert len(solids) == 1, f"{name} must be 1 fused solid, got {len(solids)}"

    out_dir = tmp_path / "mount_out"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from headless_cad.cli import main_run; sys.exit(main_run(sys.argv[1:]))",
            str(ENGINE_MOUNT_PY),
            "--out",
            str(out_dir),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    svg_text = (out_dir / "engine_mount_pair.svg").read_text(encoding="utf-8")
    assert "<polyline" in svg_text


def test_step_scan_inspection_and_gate3_clearance() -> None:
    assert TRIAL_BOARD_STEP.exists()
    summary = inspect_scan(TRIAL_BOARD_STEP)
    assert summary.bbox_min == pytest.approx((0.0, 0.0, -8.585), abs=1e-2)
    assert summary.bbox_max == pytest.approx((50.8, 34.29, 3.015), abs=1e-2)
    assert summary.extents_mm == pytest.approx((50.8, 34.29, 11.6), abs=1e-2)
    assert summary.is_watertight is True

    proc = subprocess.run(
        [sys.executable, "-m", "headless_cad.scan_verify", str(TRIAL_BOARD_STEP)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["extents_mm"][0] == pytest.approx(50.8, abs=1e-2)

    # Colliding block intersects trial_board.step -> FAIL
    colliding = Box(10.0, 10.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN)).moved(
        Pos(20.0, 12.0, -4.0)
    )
    gate_fail = check_scan_clearance_gate(
        parts={"shell": colliding},
        scan_path=TRIAL_BOARD_STEP,
        min_clearance_mm=2.0,
    )
    assert gate_fail.passed is False
    assert gate_fail.findings[0].details["code"] == "SCAN_COLLISION"

    # Standoff touching PCB bottom ONLY inside ContactZone -> PASS
    standoff = Cylinder(
        radius=2.5,
        height=5.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(25.0, 15.0, -5.0))
    gate_pass = check_scan_clearance_gate(
        parts={"standoff": standoff},
        scan_path=TRIAL_BOARD_STEP,
        min_clearance_mm=2.0,
        contact_zones=[ContactZone("pcb_pad", center=(25.0, 15.0, 0.0), radius=3.5)],
        strict=True,
    )
    assert gate_pass.passed is True


def test_one_round_one_slot_and_bad_slot_width_audit() -> None:
    plate = Box(60.0, 30.0, 4.0, align=(Align.MIN, Align.MIN, Align.MIN))
    m3_coarse = get_process_clearance_diameter("M3", process="fdm_3dp")  # 3.6 mm
    assert m3_coarse == 3.6

    round_cut = Cylinder(
        radius=0.5 * m3_coarse,
        height=8.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(15.0, 15.0, -2.0))
    slot_cut = make_obround_slot(
        width=m3_coarse, elongation=3.0, height=8.0, angle_deg=0.0
    ).moved(Pos(45.0, 15.0, -2.0))
    part_ok = Part((plate - round_cut - slot_cut).solids())

    slots = extract_obround_slots(part_ok, part_name="plate")
    assert len(slots) == 1
    assert slots[0].width == pytest.approx(3.6, abs=1e-3)
    assert slots[0].slot_length == pytest.approx(6.6, abs=1e-3)

    report_ok = run_bundle_verification(
        DesignBundle(project="slot_ok", parts={"plate": part_ok}, process="fdm_3dp"),
        strict=True,
    )
    assert report_ok.passed is True

    # Negative test: rogue 4.37 mm slot width must fail Gate 1
    bad_slot = make_obround_slot(
        width=4.37, elongation=3.0, height=8.0, angle_deg=0.0
    ).moved(Pos(45.0, 15.0, -2.0))
    part_bad = Part((plate - round_cut - bad_slot).solids())
    report_bad = run_bundle_verification(
        DesignBundle(project="slot_bad", parts={"plate": part_bad}, process="fdm_3dp")
    )
    assert report_bad.passed is False
    codes = {f.details.get("code") for f in report_bad.gate1_standards.findings}
    assert "NON_STANDARD_SLOT_WIDTH" in codes


def test_fdm_and_sheet_metal_clearance_oversize_vs_strict_cnc() -> None:
    plate = Box(40.0, 40.0, 4.0, align=(Align.MIN, Align.MIN, Align.MIN))
    # M3 Coarse is 3.6 mm; +5% oversize gives 3.78 mm (use 3.75 mm)
    oversized_m3 = get_process_clearance_diameter(
        "M3", process="fdm_3dp", clearance_oversize_pct=5.0
    )
    assert oversized_m3 == pytest.approx(3.78, abs=1e-3)

    hole = Cylinder(
        radius=0.5 * oversized_m3,
        height=8.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(20.0, 20.0, -2.0))
    part = Part((plate - hole).solids())

    # Allowed for fdm_3dp and sheet_metal
    assert (
        run_bundle_verification(
            DesignBundle(project="fdm_os", parts={"p": part}, process="fdm_3dp"),
            strict=True,
        ).passed
        is True
    )
    assert (
        run_bundle_verification(
            DesignBundle(
                project="sm_os",
                parts={"p": part},
                material="Aluminum 5052-H32",
                process="sheet_metal",
                part_thickness={"p": 4.0},
            ),
            strict=True,
        ).passed
        is True
    )
    # Rejected for strict CNC
    cnc_report = run_bundle_verification(
        DesignBundle(project="cnc_os", parts={"p": part}, process="cnc"),
        strict=True,
    )
    assert cnc_report.passed is False

    # Tap drill must NEVER be oversized even on fdm_3dp
    m4_tap_oversized = round(get_hole_diameter("M4", "tapped") * 1.05, 2)  # 3.47 mm
    tap_hole = Cylinder(
        radius=0.5 * m4_tap_oversized,
        height=8.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(20.0, 20.0, -2.0))
    tap_part = Part((plate - tap_hole).solids())
    assert (
        run_bundle_verification(
            DesignBundle(project="bad_tap", parts={"p": tap_part}, process="fdm_3dp")
        ).passed
        is False
    )


def test_pcb_enclosure_skip_drawing_e2e(tmp_path: Path) -> None:
    out_dir = tmp_path / "build_pcb"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from headless_cad.cli import main_run; sys.exit(main_run(sys.argv[1:]))",
            str(PCB_ENCLOSURE_PY),
            "--skip-drawing",
            "--out",
            str(out_dir),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    for expected in (
        out_dir / "pcb_enclosure.step",
        out_dir / "pcb_enclosure.stl",
        out_dir / "parts" / "bottom_shell.stl",
        out_dir / "parts" / "top_lid.stl",
        out_dir / "parts" / "bottom_shell.step",
        out_dir / "parts" / "top_lid.step",
        out_dir / "parts" / "bottom_shell_preview.png",
        out_dir / "parts" / "top_lid_preview.png",
        out_dir / "preview.png",
        out_dir / "verification_report.json",
    ):
        assert expected.exists(), f"Missing pcb_enclosure output: {expected}"
        assert expected.stat().st_size > 0

    # --skip-drawing must skip 2D PDF/SVG/DXF
    for skipped in (
        out_dir / "pcb_enclosure.pdf",
        out_dir / "pcb_enclosure.svg",
        out_dir / "pcb_enclosure.dxf",
    ):
        assert not skipped.exists(), f"Should not exist with --skip-drawing: {skipped}"

    report = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["gate1_standards"]["passed"] is True
    assert report["gate2_interference"]["passed"] is True
    assert report["gate3_scan"]["passed"] is True
    assert len(report["gate1_standards"]["metadata"]["detected_slots"]) == 4


def test_pcb_enclosure_step_lip_rabbet_mating_geometry() -> None:
    bundle = load_design_module(PCB_ENCLOSURE_PY)
    bottom = bundle.parts["bottom_shell"]
    top = bundle.parts["top_lid"]
    # Step lip rises 1.5 mm above SPLIT_Z (3.0 -> 4.5 mm) into top_lid's rabbet (3.0 -> 10.6 mm)
    assert bottom.bounding_box().max.Z == pytest.approx(4.5, abs=1e-2)
    assert top.bounding_box().min.Z == pytest.approx(3.0, abs=1e-2)
    assert top.bounding_box().max.Z - bottom.bounding_box().min.Z == pytest.approx(15.2, abs=1e-2)
    report = run_bundle_verification(bundle, strict=True)
    assert report.passed is True
    assert report.gate2_interference.passed is True
