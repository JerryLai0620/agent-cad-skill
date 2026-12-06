"""Example v0.2.2 design.py: ultra-slim split PETG enclosure with step-lip rabbet around upright trial_board.step."""

from __future__ import annotations

from pathlib import Path

from build123d import Align, Box, Cylinder, Part, Pos

from headless_cad.design_api import (
    ContactZone,
    DesignBundle,
    make_obround_slot,
    make_step_lip_rabbet,
)
from headless_cad.standards import get_hole_diameter, get_process_clearance_diameter

TRIAL_BOARD_STEP = Path(__file__).resolve().parent / "scans" / "trial_board.step"

# Raw trial_board.step has 8.5 mm jumper sockets pointing -Z and 1.5 mm solder pins pointing +Z.
# Flip 180 deg around X and translate (0, 34.29, 1.51) so jumper sockets face UP (+Z):
#   Solder pins:    Z in [-1.505, 0.000]
#   PCB substrate:  X in [0.00, 50.80], Y in [0.00, 34.29], Z in [0.000, 1.510]
#   Jumper sockets: X in [1.27, 3.81] & [46.99, 49.53], Y in [7.62, 33.02], Z in [1.510, 10.095]
SCAN_ROTATION_DEG = (180.0, 0.0, 0.0)
SCAN_TRANSLATION = (0.0, 34.29, 1.51)

# Upright PCB mounting hole centers (y_upright = 34.29 - y_raw, Ø2.20 mm)
PCB_MOUNT_HOLES: tuple[tuple[float, float], ...] = (
    (13.000, 27.790),
    (39.425, 27.790),
    (13.000, 10.790),
    (39.425, 11.290),
)

WALL_T = 2.4       # Supports 1.2 mm step lip + 1.2 mm outer skirt (>= 2.0 mm FDM wall)
FLOOR_CEIL_T = 2.0
LIP_WIDTH = 1.2
LIP_HEIGHT = 1.5
LIP_CLEARANCE = 0.12

# Tight perimeter clearance (1.1 mm around PCB >= 1.0 mm Gate 3) & minimal 15.20 mm total height
CAV_X0, CAV_X1 = -1.1, 51.9
CAV_Y0, CAV_Y1 = -1.1, 35.39
FLOOR_Z = -2.60    # 1.095 mm clearance below -1.505 mm solder pin tips
SPLIT_Z = 3.00     # Split plane above PCB top (Z = 1.51 mm)
CEIL_Z = 8.60      # Inner lid ceiling (7.09 mm above PCB top)

OUT_X0, OUT_X1 = CAV_X0 - WALL_T, CAV_X1 + WALL_T   # [-3.50, 54.30] -> 57.80 mm
OUT_Y0, OUT_Y1 = CAV_Y0 - WALL_T, CAV_Y1 + WALL_T   # [-3.50, 37.79] -> 41.29 mm
OUT_Z0 = FLOOR_Z - FLOOR_CEIL_T                     # -4.60 mm
OUT_Z1 = CEIL_Z + FLOOR_CEIL_T                      # +10.60 mm (0.505 mm recessed above +10.095 mm sockets)

# Four compact corner mounting tabs (upper +Y pair & lower -Y pair) for M2 Coarse through-screws
# M2 Coarse Ø2.6 mm -> edge margin >= 3.9 mm (4.2 mm used), tool radius = 2.9 mm (4.0 mm from wall)
TAB_LEFT_X = 8.0
TAB_RIGHT_X = 42.8
TAB_ROUND_W = 9.0
TAB_SLOT_W = 11.0
TAB_SLOT_ELONGATION = 1.8
TAB_PROTRUSION = 8.2
LOWER_TAB_HOLE_Y = OUT_Y0 - 4.0   # -7.50 mm
UPPER_TAB_HOLE_Y = OUT_Y1 + 4.0   # +41.79 mm


def _add_four_corner_tabs(
    shell: Part,
    z_min: float,
    z_max: float,
    m2_clr_d: float,
) -> Part:
    """Attach compact upper (+Y) and lower (-Y) pairs of M2 corner tabs (One Round + One Slot)."""
    tab_h = z_max - z_min
    result = shell

    tab_defs = [
        # Lower pair (-Y edge)
        (TAB_LEFT_X, OUT_Y0 - TAB_PROTRUSION, OUT_Y0 + 1.0, TAB_ROUND_W, False, LOWER_TAB_HOLE_Y),
        (TAB_RIGHT_X, OUT_Y0 - TAB_PROTRUSION, OUT_Y0 + 1.0, TAB_SLOT_W, True, LOWER_TAB_HOLE_Y),
        # Upper pair (+Y edge)
        (TAB_LEFT_X, OUT_Y1 - 1.0, OUT_Y1 + TAB_PROTRUSION, TAB_ROUND_W, False, UPPER_TAB_HOLE_Y),
        (TAB_RIGHT_X, OUT_Y1 - 1.0, OUT_Y1 + TAB_PROTRUSION, TAB_SLOT_W, True, UPPER_TAB_HOLE_Y),
    ]

    for cx, y0, y1, width_x, _, _ in tab_defs:
        tab = Box(
            width_x,
            y1 - y0,
            tab_h,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).moved(Pos(cx, y0, z_min))
        result = Part((result + tab).solids())

    for cx, _, _, _, is_slot, hole_y in tab_defs:
        if is_slot:
            cutter = make_obround_slot(
                width=m2_clr_d,
                elongation=TAB_SLOT_ELONGATION,
                height=tab_h + 4.0,
                angle_deg=0.0,
            ).moved(Pos(cx, hole_y, z_min - 2.0))
        else:
            cutter = Cylinder(
                radius=0.5 * m2_clr_d,
                height=tab_h + 4.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            ).moved(Pos(cx, hole_y, z_min - 2.0))
        result = Part((result - cutter).solids())

    return result


def _build_bottom_shell(m2_clr_d: float, male_lip: Part) -> Part:
    outer = Box(
        OUT_X1 - OUT_X0,
        OUT_Y1 - OUT_Y0,
        SPLIT_Z - OUT_Z0,
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(OUT_X0, OUT_Y0, OUT_Z0))

    cavity = Box(
        CAV_X1 - CAV_X0,
        CAV_Y1 - CAV_Y0,
        (SPLIT_Z + 1.0) - FLOOR_Z,
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(CAV_X0, CAV_Y0, FLOOR_Z))

    shell = Part((outer - cavity + male_lip).solids())

    # 4 M2.5 PCB standoffs rising from floor (Z = -2.60) to PCB bottom (Z = 0.00)
    # Outer R=3.4 mm (Ø6.8 mm) satisfies edge margin >= 1.5 * 2.05 = 3.075 mm.
    m25_tap_d = get_hole_diameter("M2.5", "tapped")  # 2.05 mm
    for hx, hy in PCB_MOUNT_HOLES:
        boss = Cylinder(
            radius=3.4,
            height=abs(FLOOR_Z) + 0.6,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).moved(Pos(hx, hy, FLOOR_Z - 0.6))
        shell = Part((shell + boss).solids())

    for hx, hy in PCB_MOUNT_HOLES:
        tap_hole = Cylinder(
            radius=0.5 * m25_tap_d,
            height=4.3,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).moved(Pos(hx, hy, -3.80))
        shell = Part((shell - tap_hole).solids())

    return _add_four_corner_tabs(shell, z_min=-0.6, z_max=SPLIT_Z, m2_clr_d=m2_clr_d)


def _build_top_lid(m2_clr_d: float, female_rabbet_cutter: Part) -> Part:
    outer = Box(
        OUT_X1 - OUT_X0,
        OUT_Y1 - OUT_Y0,
        OUT_Z1 - SPLIT_Z,
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(OUT_X0, OUT_Y0, SPLIT_Z))

    cavity = Box(
        CAV_X1 - CAV_X0,
        CAV_Y1 - CAV_Y0,
        CEIL_Z - (SPLIT_Z - 1.0),
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(CAV_X0, CAV_Y0, SPLIT_Z - 1.0))

    lid = Part((outer - cavity - female_rabbet_cutter).solids())

    # Upward-facing 1x10 jumper socket cutouts (+1.12..1.14 mm clearance on all 4 sides)
    for x_lo, x_hi in ((0.15, 4.95), (45.85, 50.65)):
        socket_cut = Box(
            x_hi - x_lo,
            34.15 - 6.50,
            FLOOR_CEIL_T + 2.0,
            align=(Align.MIN, Align.MIN, Align.MIN),
        ).moved(Pos(x_lo, 6.50, CEIL_Z - 1.0))
        lid = Part((lid - socket_cut).solids())

    return _add_four_corner_tabs(lid, z_min=SPLIT_Z, z_max=6.6, m2_clr_d=m2_clr_d)


def build() -> DesignBundle:
    """Build ultra-slim (57.8x57.7x15.2 mm) PETG enclosure with step-lip rabbet for upright trial_board.step."""
    m2_clr_d = get_process_clearance_diameter("M2", process="fdm_3dp")  # ISO Coarse = 2.6 mm
    male_lip, female_rabbet_cutter = make_step_lip_rabbet(
        cav_x0=CAV_X0,
        cav_x1=CAV_X1,
        cav_y0=CAV_Y0,
        cav_y1=CAV_Y1,
        split_z=SPLIT_Z,
        lip_width=LIP_WIDTH,
        lip_height=LIP_HEIGHT,
        clearance=LIP_CLEARANCE,
    )
    bottom_shell = _build_bottom_shell(m2_clr_d, male_lip)
    top_lid = _build_top_lid(m2_clr_d, female_rabbet_cutter)

    contact_zones = [
        ContactZone(
            name=f"pcb_standoff_{idx}",
            center=(hx, hy, 0.0),
            radius=3.8,
        )
        for idx, (hx, hy) in enumerate(PCB_MOUNT_HOLES, start=1)
    ]

    return DesignBundle(
        project="pcb_enclosure",
        revision="0.2.2",
        material="PETG",
        process="fdm_3dp",
        general_tolerance="ISO 2768-c",
        surface_finish="As Printed (0.2mm layer)",
        edge_break="Deburr / Chamfer 0.3mm",
        quantity=1,
        parts={
            "bottom_shell": bottom_shell,
            "top_lid": top_lid,
        },
        part_thickness={
            "bottom_shell": WALL_T,
            "top_lid": WALL_T,
        },
        scan_path=TRIAL_BOARD_STEP,
        scan_rotation_deg=SCAN_ROTATION_DEG,
        scan_translation=SCAN_TRANSLATION,
        min_scan_clearance_mm=1.0,
        contact_zones=contact_zones,
    )
