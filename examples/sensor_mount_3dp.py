"""Example v0.2.2 design.py: pure-parametric 3DP PETG proximity/optical sensor mount (no external STEP/STL needed)."""

from __future__ import annotations

from build123d import Align, Box, Cylinder, Face, Part, Pos, Rot, Vector, Wire, extrude

from headless_cad.design_api import DesignBundle, make_obround_slot
from headless_cad.standards import get_process_clearance_diameter

# Parametric dimensions (mm) — prints flat on Z = 0 with zero support material
BASE_W = 68.0
BASE_D = 34.0
BASE_T = 5.0

WALL_W = 48.0
WALL_T = 6.0
WALL_H = 46.0

# Base M4 Coarse One-Round-One-Slot mounting pair (fits 2020/3030 extrusion or flat panel)
BASE_HOLE_PITCH = 44.0     # X = -22.0 (round) and +22.0 (slot)
BASE_HOLE_Y = 22.0         # Edge margin 12.0 mm >= 1.5*4.8 = 7.2 mm; clear of wall & ribs
BASE_SLOT_ELONG = 3.0

# Vertical sensor face: central Ø12.0 functional sensor bore + 2x M3 Coarse alignment holes
SENSOR_BORE_D = 12.0       # M12 inductive/optical sensor barrel (exempted via functional_bores)
SENSOR_CENTER_Z = 26.0     # Distance to top = 20 mm >= 1.5*12 = 18 mm; to base = 26 mm >= 18 mm
SENSOR_M3_HALF_PITCH = 16.0  # X = ±16.0 (edge margin 8.0 mm >= 1.5*3.6 = 5.4 mm)

# Side reinforcing gusset ribs (45-deg self-supporting triangles, clear of M3 & M4 wrench access)
RIB_T = 4.0
RIB_Y_RUN = 10.0           # Y from 6.0 -> 16.0 (M4 tool radius 4.5 mm reaches Y = 17.5 > 16.0)
RIB_Z_RISE = 18.0          # Z from 5.0 -> 23.0


def _build_rib(x_min: float) -> Part:
    """Create a triangular side gusset rib extruded along +X."""
    pts = [
        Vector(x_min, WALL_T - 0.5, BASE_T - 0.5),
        Vector(x_min, WALL_T + RIB_Y_RUN, BASE_T - 0.5),
        Vector(x_min, WALL_T - 0.5, BASE_T + RIB_Z_RISE),
        Vector(x_min, WALL_T - 0.5, BASE_T - 0.5),
    ]
    tri_face = Face(Wire.make_polygon(pts))
    return Part(extrude(tri_face, amount=RIB_T, dir=(1, 0, 0)).solids())


def _build_sensor_mount(m4_clr: float, m3_clr: float) -> Part:
    """Build single-piece support-free 3DP sensor mount with One-Round-One-Slot base."""
    base = Box(
        BASE_W,
        BASE_D,
        BASE_T,
        align=(Align.CENTER, Align.MIN, Align.MIN),
    )
    wall = Box(
        WALL_W,
        WALL_T,
        WALL_H,
        align=(Align.CENTER, Align.MIN, Align.MIN),
    )
    # Place ribs flush with outer edges of vertical wall (X in [-24, -20] and [20, 24])
    # Clear of M3 wrench radius 3.75 mm at X = ±16.0 (16.0 + 3.75 = 19.75 < 20.0)
    left_rib = _build_rib(-0.5 * WALL_W)
    right_rib = _build_rib(0.5 * WALL_W - RIB_T)

    part = Part((base + wall + left_rib + right_rib).solids())

    # Base mounting holes: One-Round-One-Slot M4 Coarse (Ø4.8 mm & 4.8x7.8 mm slot)
    base_round = Cylinder(
        radius=0.5 * m4_clr,
        height=BASE_T + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(-0.5 * BASE_HOLE_PITCH, BASE_HOLE_Y, -2.0))
    base_slot = make_obround_slot(
        width=m4_clr,
        elongation=BASE_SLOT_ELONG,
        height=BASE_T + 4.0,
        angle_deg=0.0,
    ).moved(Pos(0.5 * BASE_HOLE_PITCH, BASE_HOLE_Y, -2.0))
    part = Part((part - base_round - base_slot).solids())

    # Central functional sensor aperture (Ø12.0 +0.2 mm) along Y
    sensor_bore = Cylinder(
        radius=0.5 * SENSOR_BORE_D,
        height=WALL_T + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(0.0, -2.0, SENSOR_CENTER_Z) * Rot(-90.0, 0.0, 0.0))
    part = Part((part - sensor_bore).solids())

    # Flanking M3 Coarse accessory/flange clearance holes (Ø3.6 mm) along Y
    for sx in (-SENSOR_M3_HALF_PITCH, SENSOR_M3_HALF_PITCH):
        m3_hole = Cylinder(
            radius=0.5 * m3_clr,
            height=WALL_T + 4.0,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).moved(Pos(sx, -2.0, SENSOR_CENTER_Z) * Rot(-90.0, 0.0, 0.0))
        part = Part((part - m3_hole).solids())

    return part


def build() -> DesignBundle:
    """Build pure-parametric 3DP PETG sensor mount (no external scan required)."""
    m4_clr = get_process_clearance_diameter("M4", process="fdm_3dp")  # ISO Coarse = 4.8 mm
    m3_clr = get_process_clearance_diameter("M3", process="fdm_3dp")  # ISO Coarse = 3.6 mm

    mount = _build_sensor_mount(m4_clr=m4_clr, m3_clr=m3_clr)

    return DesignBundle(
        project="sensor_mount_3dp",
        revision="0.2.2",
        material="PETG",
        process="fdm_3dp",
        general_tolerance="ISO 2768-c",
        surface_finish="As Printed (0.2mm layer, 4 walls, 25% gyroid)",
        edge_break="Deburr / Chamfer 0.3mm",
        quantity=1,
        parts={"sensor_mount": mount},
        part_thickness={"sensor_mount": WALL_T},
        functional_bores={"sensor_mount": ["12.0 +0.2"]},
    )
