"""Regression tests for 2D slot annotations, flat DXF cutouts, and sheet-metal bend DFM fixes."""

from __future__ import annotations

from pathlib import Path

import ezdxf
from build123d import Align, Box, Cylinder, Part, Pos, Rot, fillet

from headless_cad.design_api import (
    BendSpec,
    DesignBundle,
    FlatCircleCutout,
    FlatSlotCutout,
    SheetMetalInfo,
    make_obround_slot,
)
from headless_cad.drawing import (
    build_assembly_sheet,
    build_part_detail_sheet,
    export_sheet_metal_flat_dxf,
)
from headless_cad.standards import get_process_clearance_diameter
from headless_cad.verify import run_bundle_verification


def _make_clean_l_bracket() -> DesignBundle:
    """Build a self-contained compliant 90-deg Aluminum 5052-H32 L-bracket with round + slot holes."""
    t = 2.5
    r_in = 2.5
    horiz = Box(70.0, 48.0, t, align=(Align.MIN, Align.MIN, Align.MIN))
    vert = Box(70.0, t, 56.0, align=(Align.MIN, Align.MIN, Align.MIN))
    raw = Part((horiz + vert).solids())

    inner_edge = [
        e
        for e in raw.edges()
        if abs(e.position_at(0.5).Y - t) < 1e-3 and abs(e.position_at(0.5).Z - t) < 1e-3
    ]
    part = Part(fillet(inner_edge, r_in).solids())
    outer_edge = [
        e
        for e in part.edges()
        if abs(e.position_at(0.5).Y) < 1e-3 and abs(e.position_at(0.5).Z) < 1e-3
    ]
    part = Part(fillet(outer_edge, r_in + t).solids())

    m6_clr = get_process_clearance_diameter("M6", process="sheet_metal")
    m5_clr = get_process_clearance_diameter("M5", process="sheet_metal")

    base_round = Cylinder(
        radius=0.5 * m6_clr,
        height=t + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(17.0, 29.0, -2.0))
    base_slot = make_obround_slot(
        width=m6_clr, elongation=4.0, height=t + 4.0, angle_deg=0.0
    ).moved(Pos(53.0, 29.0, -2.0))
    vert_round = Cylinder(
        radius=0.5 * m5_clr,
        height=t + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(17.0, -2.0, 34.0) * Rot(-90.0, 0.0, 0.0))
    vert_slot = make_obround_slot(
        width=m5_clr, elongation=4.0, height=t + 4.0, angle_deg=0.0
    ).moved(Pos(53.0, -2.0, 34.0) * Rot(-90.0, 0.0, 0.0))
    part = Part((part - base_round - base_slot - vert_round - vert_slot).solids())

    return DesignBundle(
        project="sm_fix_check",
        parts={"l_bracket": part},
        material="Aluminum 5052-H32",
        process="sheet_metal",
        part_thickness={"l_bracket": t},
        sheet_metal={
            "l_bracket": SheetMetalInfo(
                thickness=t,
                width=70.0,
                bends=[
                    BendSpec(
                        angle_deg=90.0,
                        inner_radius=r_in,
                        k_factor=0.40,
                        flange_lengths=(43.0, 51.0),
                    )
                ],
                flat_circles=[
                    FlatCircleCutout(center=(17.0, 19.0), diameter=m6_clr),
                    FlatCircleCutout(center=(17.0, 77.5), diameter=m5_clr),
                ],
                flat_slots=[
                    FlatSlotCutout(center=(53.0, 19.0), width=m6_clr, elongation=4.0),
                    FlatSlotCutout(center=(53.0, 77.5), width=m5_clr, elongation=4.0),
                ],
            )
        },
    )


def test_sheet_metal_slot_near_bend_triggers_dfm_warning() -> None:
    t = 2.5
    r_in = 2.5
    horiz = Box(60.0, 40.0, t, align=(Align.MIN, Align.MIN, Align.MIN))
    vert = Box(60.0, t, 45.0, align=(Align.MIN, Align.MIN, Align.MIN))
    raw = Part((horiz + vert).solids())
    inner_edge = [
        e
        for e in raw.edges()
        if abs(e.position_at(0.5).Y - t) < 1e-3 and abs(e.position_at(0.5).Z - t) < 1e-3
    ]
    part = Part(fillet(inner_edge, r_in).solids())
    # M5 Coarse slot (width 5.8) next to bend axis (Y=5.0): center Y=10.0 -> edge=2.1 < 7.5
    m5_clr = get_process_clearance_diameter("M5", process="sheet_metal")
    slot = make_obround_slot(
        width=m5_clr, elongation=4.0, height=8.0, angle_deg=0.0
    ).moved(Pos(30.0, 10.0, -2.0))
    part = Part((part - slot).solids())

    bundle = DesignBundle(
        project="sm_slot_near_bend",
        parts={"b": part},
        material="Aluminum 5052-H32",
        process="sheet_metal",
        part_thickness={"b": t},
        sheet_metal={
            "b": SheetMetalInfo(
                thickness=t,
                width=60.0,
                bends=[BendSpec(angle_deg=90.0, inner_radius=r_in)],
            )
        },
    )
    report = run_bundle_verification(bundle)
    assert report.gate4_dfm is not None
    slot_warnings = [
        f
        for f in report.gate4_dfm.findings
        if f.details.get("code") == "SHEET_METAL_HOLE_NEAR_BEND"
        and f.details.get("feature") == "slot"
    ]
    assert len(slot_warnings) == 1


def test_sheet_metal_3d_bend_with_flat_bend_line_no_false_positive() -> None:
    """Flat-pattern 2D bend_line_start/end must not falsely flag vertical-flange 3D holes."""
    bundle = _make_clean_l_bracket()
    sm = bundle.sheet_metal["l_bracket"]
    sm.bends[0].bend_line_start = (0.0, 29.0)
    sm.bends[0].bend_line_end = (70.0, 29.0)
    report = run_bundle_verification(bundle, strict=True)
    assert report.passed is True
    assert report.gate4_dfm is not None
    assert report.gate4_dfm.warning_count == 0


def test_part_detail_sheet_slots_and_flat_dxf_cutouts(tmp_path: Path) -> None:
    bundle = _make_clean_l_bracket()
    report = run_bundle_verification(bundle, strict=True)

    asm_sheet = build_assembly_sheet(bundle, verification_report=report)
    asm_texts = [t.text for t in asm_sheet.texts]
    assert any("ASSEMBLY (1/2)" in t for t in asm_texts)
    assert not any("ASSEMBLY (1/N)" in t for t in asm_texts)

    detail_sheet = build_part_detail_sheet(
        "l_bracket", bundle.parts["l_bracket"], bundle, verification_report=report
    )
    detail_texts = [t.text for t in detail_sheet.texts]
    assert "S1" in detail_texts
    assert "S2" in detail_texts
    assert any("S1: Slot 5.8x9.8" in t and "X=53.0, Z=34.0" in t for t in detail_texts)
    assert any("S2: Slot 7.0x11.0" in t and "X=53.0, Y=29.0" in t for t in detail_texts)

    flat_path = export_sheet_metal_flat_dxf(
        "l_bracket", bundle.sheet_metal["l_bracket"], tmp_path / "l_bracket_flat.dxf"
    )
    doc = ezdxf.readfile(str(flat_path))
    msp = list(doc.modelspace())
    assert len([e for e in msp if e.dxftype() == "CIRCLE" and e.dxf.layer == "CUT_OUTLINE"]) == 2
    assert len([e for e in msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "CUT_OUTLINE"]) == 3
    assert any("BA=" in e.dxf.text and "K=0.40" in e.dxf.text for e in msp if e.dxftype() == "TEXT")
