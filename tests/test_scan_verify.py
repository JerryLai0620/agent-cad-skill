"""Tests for Gate 3: 3D scan inspection (`cad-inspect-scan`) and keep-out clearance."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import trimesh
from build123d import Align, Box, Pos

from headless_cad.design_api import ContactZone
from headless_cad.scan_verify import check_scan_clearance_gate, inspect_scan


def _write_synthetic_scan(scan_path: Path) -> Path:
    # Base pad below Z=0 + cylindrical obstacle pipe at (Y=30, Z=15, R=8) along X
    pad = trimesh.creation.box(extents=[100.0, 40.0, 10.0])
    pad.apply_translation([0.0, 0.0, -5.0])

    pipe = trimesh.creation.cylinder(radius=8.0, height=100.0, sections=24)
    rot_y = trimesh.transformations.rotation_matrix(np.pi / 2.0, [0.0, 1.0, 0.0])
    pipe.apply_transform(rot_y)
    pipe.apply_translation([0.0, 30.0, 15.0])

    combined = trimesh.util.concatenate([pad, pipe])
    combined.export(str(scan_path))
    return scan_path


def test_inspect_scan_and_cli_summary(tmp_path: Path) -> None:
    scan_file = _write_synthetic_scan(tmp_path / "env.stl")
    summary = inspect_scan(scan_file)
    assert summary.vertex_count > 0
    assert summary.face_count > 0
    assert summary.is_watertight is True
    assert summary.extents_mm[0] == 100.0

    proc = subprocess.run(
        [sys.executable, "-m", "headless_cad.scan_verify", str(scan_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    parsed = json.loads(proc.stdout)
    assert parsed["vertex_count"] == summary.vertex_count
    assert parsed["is_watertight"] is True


def test_scan_collision_detected_with_coordinates(tmp_path: Path) -> None:
    scan_file = _write_synthetic_scan(tmp_path / "env.stl")
    # Bracket arm crosses straight through the obstacle pipe at (Y=30, Z=15)
    colliding_part = Box(20.0, 30.0, 20.0, align=(Align.CENTER, Align.MIN, Align.MIN)).moved(
        Pos(0.0, 15.0, 5.0)
    )
    gate = check_scan_clearance_gate(
        parts={"arm": colliding_part},
        scan_path=scan_file,
        min_clearance_mm=3.0,
        contact_zones=[],
    )
    assert gate.passed is False
    assert gate.failure_count == 1
    finding = gate.findings[0]
    assert finding.details["code"] == "SCAN_COLLISION"
    cx, cy, cz = finding.details["collision_center"]
    assert -10.0 <= cx <= 10.0
    assert 20.0 <= cy <= 40.0
    assert 5.0 <= cz <= 25.0
    assert len(gate.metadata["collision_points"]) > 0


def test_scan_low_clearance_warns_default_and_fails_strict(tmp_path: Path) -> None:
    scan_file = _write_synthetic_scan(tmp_path / "env.stl")
    # Pipe top is Z = 15 + 8 = 23.0; place part starting at Z = 24.5 -> 1.5 mm clearance
    close_part = Box(20.0, 20.0, 10.0, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(
        Pos(0.0, 30.0, 24.5)
    )

    gate_default = check_scan_clearance_gate(
        parts={"arm": close_part},
        scan_path=scan_file,
        min_clearance_mm=3.0,
        strict=False,
    )
    assert gate_default.passed is True
    assert gate_default.warning_count == 1
    assert gate_default.findings[0].details["code"] == "SCAN_CLEARANCE_LOW"
    assert gate_default.findings[0].details["min_distance_mm"] < 2.0

    gate_strict = check_scan_clearance_gate(
        parts={"arm": close_part},
        scan_path=scan_file,
        min_clearance_mm=3.0,
        strict=True,
    )
    assert gate_strict.passed is False
    assert gate_strict.failure_count == 1


def test_contact_zone_mating_passes_while_pipe_is_cleared(tmp_path: Path) -> None:
    scan_file = _write_synthetic_scan(tmp_path / "env.stl")
    # Flange rests directly on chassis pad Z = 0 at Y in [-8, 8] inside contact zone
    flange = Box(20.0, 16.0, 10.0, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(
        Pos(0.0, 0.0, 0.0)
    )
    zones = [ContactZone(name="chassis_pad", center=(0.0, 0.0, -5.0), radius=16.0)]
    gate = check_scan_clearance_gate(
        parts={"flange": flange},
        scan_path=scan_file,
        min_clearance_mm=3.0,
        contact_zones=zones,
        strict=True,
    )
    assert gate.passed is True
    assert gate.warning_count == 0
    assert gate.failure_count == 0
