"""Example v0.2 design.py: symmetric engine mount pair with Loft transition avoiding a 3D scan obstacle."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh
from build123d import Align, Box, Cylinder, Part, Pos, Rectangle, Rot, loft

from headless_cad.design_api import ContactZone, DesignBundle
from headless_cad.standards import get_hole_diameter

SCAN_PATH = Path(__file__).resolve().parent / "scans" / "engine_bay.stl"


def ensure_synthetic_engine_bay_scan(path: Path = SCAN_PATH) -> Path:
    """Create a synthetic watertight engine-bay STL (chassis pad, engine boss, coolant pipe)."""
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Chassis rail plate below Z = 0
    chassis = trimesh.creation.box(extents=[200.0, 60.0, 12.0])
    chassis.apply_translation([0.0, 0.0, -6.0])

    # 2. Engine block mounting boss starting at Y = 65
    engine = trimesh.creation.box(extents=[160.0, 30.0, 76.0])
    engine.apply_translation([0.0, 80.0, 75.0])

    # 3. Obstacle coolant pipe running along X at (Y=30, Z=22), diameter=20 mm
    pipe = trimesh.creation.cylinder(radius=10.0, height=200.0, sections=32)
    rot_y = trimesh.transformations.rotation_matrix(np.pi / 2.0, [0.0, 1.0, 0.0])
    pipe.apply_transform(rot_y)
    pipe.apply_translation([0.0, 30.0, 22.0])

    combined = trimesh.util.concatenate([chassis, engine, pipe])
    combined.export(str(path))
    return path


def _build_single_mount(x_center: float) -> Part:
    """Build one connected mounting bracket at `x_center` avoiding the (Y=30, Z=22) pipe."""
    # Base flange resting on chassis Z = 0..12, X in [x_c-28, x_c+28], Y in [-21, 13]
    base_flange = Box(
        56.0,
        34.0,
        12.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(x_center, -4.0, 0.0))

    # Engine flange mating against engine boss at Y = 65, X in [x_c-26, x_c+26], Z in [38, 90]
    engine_flange = Box(
        52.0,
        14.0,
        52.0,
        align=(Align.CENTER, Align.MIN, Align.MIN),
    ).moved(Pos(x_center, 51.0, 38.0))

    # Monotonic 4-section Loft arm arching over the coolant pipe (Y in [20, 40], Z in [12, 32]).
    # Embedded into base_flange (Z=10) and engine_flange (Y=56) while clear of M8 wrench cylinders (Y<=1.5).
    s0 = Rectangle(30.0, 8.0).face().moved(Pos(x_center, 9.0, 10.0))
    s1 = Rectangle(28.0, 10.0).face().moved(Pos(x_center, 13.5, 40.0))
    s2 = Rectangle(32.0, 14.0).face().moved(Pos(x_center, 32.0, 48.0))
    s3 = Rectangle(36.0, 10.0).face().moved(Pos(x_center, 56.0, 56.0))
    bridge = loft([s0, s1, s2, s3])

    part = Part((base_flange + engine_flange + bridge).solids())

    # Drill 2x M8 medium clearance holes (Ø9.0 mm) at Y=-6.0 (edge margin >= 14.0 mm >= 1.5*D)
    m8_clr = get_hole_diameter("M8", "clearance", "medium")
    for dx in (-14.0, 14.0):
        hole = Cylinder(
            radius=0.5 * m8_clr,
            height=18.0,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).moved(Pos(x_center + dx, -6.0, -3.0))
        part = Part((part - hole).solids())

    # Drill 1x functional bushing bore (Ø16.0 H7) on engine flange at (x_c, Y, Z=64)
    bushing = Cylinder(
        radius=8.0,
        height=20.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(x_center, 48.0, 64.0) * Rot(-90.0, 0.0, 0.0))
    part = Part((part - bushing).solids())
    return part


def build() -> DesignBundle:
    """Build symmetric left/right engine mounts with scan keep-out verification."""
    scan_file = ensure_synthetic_engine_bay_scan()
    mount_left = _build_single_mount(-48.0)
    mount_right = _build_single_mount(48.0)

    return DesignBundle(
        project="engine_mount_pair",
        revision="0.2",
        material="Aluminum 6061-T6",
        process="cnc",
        general_tolerance="ISO 2768-m",
        surface_finish="Clear Anodize",
        edge_break="Break all sharp edges C0.5 / Deburr",
        quantity=1,
        parts={
            "mount_left": mount_left,
            "mount_right": mount_right,
        },
        part_thickness={
            "mount_left": 12.0,
            "mount_right": 12.0,
        },
        functional_bores={
            "mount_left": ["16.0 H7"],
            "mount_right": ["16.0 H7"],
        },
        scan_path=scan_file,
        min_scan_clearance_mm=3.0,
        contact_zones=[
            ContactZone(name="chassis_pad_left", center=(-48.0, -4.0, -8.0), radius=34.5),
            ContactZone(name="chassis_pad_right", center=(48.0, -4.0, -8.0), radius=34.5),
            ContactZone(name="engine_pad_left", center=(-48.0, 79.0, 64.0), radius=43.0),
            ContactZone(name="engine_pad_right", center=(48.0, 79.0, 64.0), radius=43.0),
        ],
    )
