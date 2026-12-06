"""Tests for v0.2.1 DFM, sheet-metal rules, edge margin, tool access, and drawings."""

from __future__ import annotations

from pathlib import Path

import ezdxf
from build123d import Align, Box, Cylinder, Part, Pos, fillet

from headless_cad.design_api import BendSpec, DesignBundle, SheetMetalInfo
from headless_cad.drawing import (
    export_sheet_metal_flat_dxf,
    generate_bundle_drawings,
)
from headless_cad.standards import get_hole_diameter
from headless_cad.verify import run_bundle_verification


def test_cnc_high_material_removal_triggers_warning() -> None:
    # Thin L-shape inside a large bounding box -> > 75% material removed
    horiz = Box(100.0, 80.0, 5.0, align=(Align.MIN, Align.MIN, Align.MIN))
    vert = Box(100.0, 5.0, 80.0, align=(Align.MIN, Align.MIN, Align.MIN))
    part = Part((horiz + vert).solids())
    bundle = DesignBundle(project="thin_cnc", parts={"bracket": part}, process="cnc")
    report = run_bundle_verification(bundle)
    assert report.passed is True
    assert report.gate4_dfm is not None
    codes = {f.details.get("code") for f in report.gate4_dfm.findings}
    assert "CNC_HIGH_MATERIAL_REMOVAL" in codes


def test_sheet_metal_material_thick_bend_and_hole_proximity_warnings() -> None:
    # Build a 6 mm thick L-bracket with tight R=2 mm inner bend and a hole near the bend
    t = 6.0
    r_inner = 2.0
    horiz = Box(60.0, 40.0, t, align=(Align.MIN, Align.MIN, Align.MIN))
    vert = Box(60.0, t, 50.0, align=(Align.MIN, Align.MIN, Align.MIN))
    raw = Part((horiz + vert).solids())
    inner_edges = [
        e
        for e in raw.edges()
        if abs(e.position_at(0.5).Y - t) < 1e-3 and abs(e.position_at(0.5).Z - t) < 1e-3
    ]
    bent = Part(fillet(inner_edges, r_inner).solids())
    # Drill M5 clearance (Ø5.5 mm) centered at Y = 14.0 -> edge at 14 - 2.75 - 8.0 = 3.25 < 2*6 + 2 = 14
    hole = Cylinder(
        radius=0.5 * get_hole_diameter("M5", "clearance", "medium"),
        height=12.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(30.0, 14.0, -3.0))
    bent = Part((bent - hole).solids())

    bundle = DesignBundle(
        project="sm_bad",
        parts={"sm_bracket": bent},
        material="Aluminum 6061-T6",
        process="sheet_metal",
        part_thickness={"sm_bracket": t},
        sheet_metal={
            "sm_bracket": SheetMetalInfo(
                thickness=t,
                width=60.0,
                bends=[
                    BendSpec(
                        angle_deg=90.0,
                        inner_radius=r_inner,
                        flange_lengths=(40.0, 50.0),
                    )
                ],
            )
        },
    )
    report = run_bundle_verification(bundle)
    assert report.gate4_dfm is not None
    codes = {f.details.get("code") for f in report.gate4_dfm.findings}
    assert "SHEET_METAL_BRITTLE_MATERIAL" in codes
    assert "SHEET_METAL_THICK_PLATE" in codes
    assert "SHEET_METAL_TIGHT_BEND_RADIUS" in codes
    assert "SHEET_METAL_HOLE_NEAR_BEND" in codes


def test_edge_margin_and_tool_access_warnings_on_trapped_hole() -> None:
    # Build L-bracket with vertical wall Y in [0, 6], flange Z in [0, 6],
    # and place an M5 clearance hole (Ø5.5) at (30, 8.5) -> both close to outer/wall
    # and socket-head wrench cylinder (Ø10.5) hits the vertical wall!
    horiz = Box(60.0, 30.0, 6.0, align=(Align.MIN, Align.MIN, Align.MIN))
    vert = Box(60.0, 6.0, 40.0, align=(Align.MIN, Align.MIN, Align.MIN))
    part = Part((horiz + vert).solids())

    # M5 clearance near Y=8.5 (tool radius 5.25 -> hits Y<6 vertical wall!)
    # Plus M5 clearance near X=6.0 (edge margin 6.0 < 1.5*5.5 = 8.25!)
    for hx, hy in ((30.0, 8.5), (6.0, 20.0)):
        cyl = Cylinder(
            radius=0.5 * get_hole_diameter("M5", "clearance", "medium"),
            height=12.0,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).moved(Pos(hx, hy, -3.0))
        part = Part((part - cyl).solids())

    bundle = DesignBundle(project="trap_test", parts={"bracket": part})
    report_warn = run_bundle_verification(bundle, strict=False)
    codes = {f.details.get("code") for f in report_warn.gate1_standards.findings}
    assert "TOOL_ACCESS_OBSTRUCTED" in codes
    assert "EDGE_MARGIN_TOO_SMALL" in codes

    # In --strict mode, obstructed tool access escalates to FAIL
    report_strict = run_bundle_verification(bundle, strict=True)
    assert report_strict.passed is False


def test_sheet_metal_flat_dxf_and_multipage_functional_callout(tmp_path: Path) -> None:
    sm_info = SheetMetalInfo(
        thickness=3.0,
        width=60.0,
        bends=[BendSpec(angle_deg=90.0, inner_radius=3.0, flange_lengths=(35.0, 45.0))],
    )
    flat_path = export_sheet_metal_flat_dxf("sm_part", sm_info, tmp_path / "sm_part_flat.dxf")
    assert flat_path.exists()
    doc = ezdxf.readfile(str(flat_path))
    layers = {e.dxf.layer for e in doc.modelspace()}
    assert {"CUT_OUTLINE", "BEND_LINE", "TEXT"} <= layers

    # Also test Part Detail Sheet outputs multi-page PDF + H1 + functional H7 callout
    block = Box(60.0, 60.0, 10.0, align=(Align.MIN, Align.MIN, Align.MIN))
    bore = Cylinder(
        radius=11.0,
        height=16.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(30.0, 30.0, -3.0))
    part = Part((block - bore).solids())

    bundle = DesignBundle(
        project="sm_drawing_demo",
        parts={"sm_part": part},
        material="Aluminum 5052-H32",
        process="sheet_metal",
        surface_finish="Powder Coat",
        quantity=4,
        functional_bores={"sm_part": ["22.0 H7"]},
        part_thickness={"sm_part": 3.0},
        sheet_metal={"sm_part": sm_info},
    )
    report = run_bundle_verification(bundle)
    outs = generate_bundle_drawings(bundle, tmp_path / "out", verification_report=report)
    assert outs["page_count"] == 2
    assert outs["pdf"].exists()
    assert "sm_part" in outs["flat_dxfs"]
    assert outs["flat_dxfs"]["sm_part"].exists()
