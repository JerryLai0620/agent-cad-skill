"""Example v0.2.2 design.py: 90-deg Aluminum 5052-H32 sheet-metal bracket with One-Round-One-Slot holes & 1:1 flat DXF."""

from __future__ import annotations

import math

from build123d import Align, Box, Cylinder, Part, Pos, Rot, fillet

from headless_cad.design_api import (
    BendSpec,
    DesignBundle,
    FlatCircleCutout,
    FlatSlotCutout,
    SheetMetalInfo,
    make_obround_slot,
)
from headless_cad.standards import get_process_clearance_diameter

# Sheet-metal geometry parameters (mm)
THICKNESS = 2.5          # < 6.0 mm (passes SHEET_METAL_THICK_PLATE)
INNER_RADIUS = 2.5       # >= 1.0 * t (passes SHEET_METAL_TIGHT_BEND_RADIUS)
OUTER_RADIUS = INNER_RADIUS + THICKNESS  # Concentric outer bend radius = 5.0 mm
K_FACTOR = 0.40          # Air-bending K-factor for Aluminum 5052-H32 (R = t)

WIDTH = 70.0             # Bracket width along X: [0, 70]
BASE_LEG_OUTER = 48.0    # Horizontal flange outer length along Y: [0, 48]
VERT_LEG_OUTER = 56.0    # Vertical flange outer height along Z: [0, 56]
CORNER_FILLET_R = 4.0    # Deburred outer flange corner radius (convex)

# Mounting hole layout: One-Round-One-Slot on both flanges to absorb pitch tolerance
# Min hole-to-bend edge clearance required by Gate 4: 2*t + R = 7.5 mm
# Bend cylinder axis sits at (Y = t + R = 5.0, Z = t + R = 5.0).
HOLE_X_LEFT = 17.0       # Round hole center (edge margin = 17.0 mm)
HOLE_X_RIGHT = 53.0      # Obround slot center (pitch = 36.0 mm)
BASE_HOLE_Y = 29.0       # Dist from bend axis = 24.0 mm; edge = 24.0 - 3.5 = 20.5 >= 7.5 mm
VERT_HOLE_Z = 34.0       # Dist from bend axis = 29.0 mm; edge = 29.0 - 2.9 = 26.1 >= 7.5 mm
SLOT_ELONGATION = 4.0    # Center-to-center obround elongation along X


def _build_l_bracket(m6_clr: float, m5_clr: float) -> Part:
    """Build concentric 90-degree bent L-bracket with M6 base & M5 vertical One-Round-One-Slot holes."""
    base_flange = Box(
        WIDTH,
        BASE_LEG_OUTER,
        THICKNESS,
        align=(Align.MIN, Align.MIN, Align.MIN),
    )
    vert_flange = Box(
        WIDTH,
        THICKNESS,
        VERT_LEG_OUTER,
        align=(Align.MIN, Align.MIN, Align.MIN),
    )
    raw = Part((base_flange + vert_flange).solids())

    # Concentric 90-degree sheet-metal bend: inner R = t, outer R = R_in + t
    inner_edge = [
        e
        for e in raw.edges()
        if abs(e.position_at(0.5).Y - THICKNESS) < 1e-3
        and abs(e.position_at(0.5).Z - THICKNESS) < 1e-3
    ]
    part = Part(fillet(inner_edge, INNER_RADIUS).solids())

    # Select outer edge from the already-filleted `part` so both fillets are preserved!
    outer_edge = [
        e
        for e in part.edges()
        if abs(e.position_at(0.5).Y) < 1e-3 and abs(e.position_at(0.5).Z) < 1e-3
    ]
    part = Part(fillet(outer_edge, OUTER_RADIUS).solids())

    # Fillet the 4 free outer corners for safety / deburring (convex only)
    free_corner_edges = [
        e
        for e in part.edges()
        if (
            # Base flange front corners (Y = BASE_LEG_OUTER, vertical along Z)
            (
                abs(e.position_at(0.5).Y - BASE_LEG_OUTER) < 1e-3
                and abs(e.position_at(0.5).Z - 0.5 * THICKNESS) < 1e-3
                and (
                    abs(e.position_at(0.5).X) < 1e-3
                    or abs(e.position_at(0.5).X - WIDTH) < 1e-3
                )
            )
            # Vertical flange top corners (Z = VERT_LEG_OUTER, along Y)
            or (
                abs(e.position_at(0.5).Z - VERT_LEG_OUTER) < 1e-3
                and abs(e.position_at(0.5).Y - 0.5 * THICKNESS) < 1e-3
                and (
                    abs(e.position_at(0.5).X) < 1e-3
                    or abs(e.position_at(0.5).X - WIDTH) < 1e-3
                )
            )
        )
    ]
    if free_corner_edges:
        part = Part(fillet(free_corner_edges, CORNER_FILLET_R).solids())

    # Base flange (Z-axis): M6 Coarse One-Round-One-Slot (Ø7.0 mm, 7.0x11.0 mm slot)
    base_round = Cylinder(
        radius=0.5 * m6_clr,
        height=THICKNESS + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(HOLE_X_LEFT, BASE_HOLE_Y, -2.0))
    base_slot = make_obround_slot(
        width=m6_clr,
        elongation=SLOT_ELONGATION,
        height=THICKNESS + 4.0,
        angle_deg=0.0,
    ).moved(Pos(HOLE_X_RIGHT, BASE_HOLE_Y, -2.0))
    part = Part((part - base_round - base_slot).solids())

    # Vertical flange (Y-axis): M5 Coarse One-Round-One-Slot (Ø5.8 mm, 5.8x9.8 mm slot)
    vert_round = Cylinder(
        radius=0.5 * m5_clr,
        height=THICKNESS + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(HOLE_X_LEFT, -2.0, VERT_HOLE_Z) * Rot(-90.0, 0.0, 0.0))
    vert_slot = make_obround_slot(
        width=m5_clr,
        elongation=SLOT_ELONGATION,
        height=THICKNESS + 4.0,
        angle_deg=0.0,
    ).moved(Pos(HOLE_X_RIGHT, -2.0, VERT_HOLE_Z) * Rot(-90.0, 0.0, 0.0))
    part = Part((part - vert_round - vert_slot).solids())

    return part


def _build_sheet_metal_info(m6_clr: float, m5_clr: float) -> SheetMetalInfo:
    """Compute exact 1:1 flat pattern with bend allowance BA = (pi/2)*(R + K*t) and cutouts."""
    bend_zone = INNER_RADIUS + THICKNESS
    flat_leg_base = BASE_LEG_OUTER - bend_zone   # 43.0 mm
    flat_leg_vert = VERT_LEG_OUTER - bend_zone   # 51.0 mm
    bend_allowance = math.radians(90.0) * (INNER_RADIUS + K_FACTOR * THICKNESS)

    # Flat-pattern Y coordinates (0 at base flange tip -> bend -> vertical flange tip):
    # Base hole distance from base tip = BASE_LEG_OUTER - BASE_HOLE_Y
    y_base_hole = BASE_LEG_OUTER - BASE_HOLE_Y
    # Vertical hole distance from bend tangent = VERT_HOLE_Z - bend_zone
    y_vert_hole = flat_leg_base + bend_allowance + (VERT_HOLE_Z - bend_zone)

    return SheetMetalInfo(
        thickness=THICKNESS,
        width=WIDTH,
        bends=[
            BendSpec(
                angle_deg=90.0,
                inner_radius=INNER_RADIUS,
                k_factor=K_FACTOR,
                flange_lengths=(flat_leg_base, flat_leg_vert),
            )
        ],
        flat_circles=[
            FlatCircleCutout(center=(HOLE_X_LEFT, y_base_hole), diameter=m6_clr),
            FlatCircleCutout(center=(HOLE_X_LEFT, y_vert_hole), diameter=m5_clr),
        ],
        flat_slots=[
            FlatSlotCutout(
                center=(HOLE_X_RIGHT, y_base_hole),
                width=m6_clr,
                elongation=SLOT_ELONGATION,
                angle_deg=0.0,
            ),
            FlatSlotCutout(
                center=(HOLE_X_RIGHT, y_vert_hole),
                width=m5_clr,
                elongation=SLOT_ELONGATION,
                angle_deg=0.0,
            ),
        ],
    )


def build() -> DesignBundle:
    """Build an Aluminum 5052-H32 sheet-metal bracket with full DFM & 1:1 flat DXF metadata."""
    m6_clr = get_process_clearance_diameter("M6", process="sheet_metal")  # ISO Coarse = 7.0 mm
    m5_clr = get_process_clearance_diameter("M5", process="sheet_metal")  # ISO Coarse = 5.8 mm

    bracket = _build_l_bracket(m6_clr=m6_clr, m5_clr=m5_clr)
    sm_info = _build_sheet_metal_info(m6_clr=m6_clr, m5_clr=m5_clr)

    return DesignBundle(
        project="sheet_metal_bracket",
        revision="0.2.2",
        material="Aluminum 5052-H32",
        process="sheet_metal",
        general_tolerance="ISO 2768-m",
        surface_finish="Clear Chromate / Bead Blast",
        edge_break="Deburr all laser-cut edges",
        quantity=2,
        parts={"l_bracket": bracket},
        part_thickness={"l_bracket": THICKNESS},
        sheet_metal={"l_bracket": sm_info},
    )
