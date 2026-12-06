"""3D scan inspection (`cad-inspect-scan`) and Gate 3 scan clearance/collision verification."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import trimesh
from build123d import Part, Solid, import_step

from headless_cad.design_api import ContactZone
from headless_cad.verify import Finding, GateResult, Severity


@dataclass
class ScanSummary:
    """Geometric summary of a 3D scan mesh file (.stl / .obj / .ply)."""

    file_path: str
    vertex_count: int
    face_count: int
    bbox_min: tuple[float, float, float]
    bbox_max: tuple[float, float, float]
    extents_mm: tuple[float, float, float]
    centroid: tuple[float, float, float]
    is_watertight: bool
    volume_mm3: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def apply_scan_transform(
    mesh: trimesh.Trimesh,
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> trimesh.Trimesh:
    """Apply XYZ Euler rotation (degrees) followed by translation (mm) to a scan mesh."""
    rx, ry, rz = rotation_deg
    tx, ty, tz = translation
    if abs(rx) > 1e-9 or abs(ry) > 1e-9 or abs(rz) > 1e-9:
        mat = trimesh.transformations.euler_matrix(
            np.radians(rx), np.radians(ry), np.radians(rz), axes="sxyz"
        )
        mesh = mesh.copy()
        mesh.apply_transform(mat)
    if abs(tx) > 1e-9 or abs(ty) > 1e-9 or abs(tz) > 1e-9:
        mesh = mesh.copy()
        mesh.apply_translation([tx, ty, tz])
    return mesh


def load_scan_mesh(
    path: str | Path,
    deflection: float = 0.25,
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> trimesh.Trimesh:
    """Load a .stl, .obj, .ply, or .step/.stp scan file into a single trimesh.Trimesh."""
    mesh_path = Path(path)
    if not mesh_path.exists():
        raise FileNotFoundError(f"Scan mesh file not found: {mesh_path}")

    if mesh_path.suffix.lower() in (".step", ".stp"):
        shape = import_step(str(mesh_path))
        solids = list(shape.solids()) if hasattr(shape, "solids") else []
        if solids:
            meshes = [solid_to_trimesh(s, deflection=deflection) for s in solids]
            loaded = (
                meshes[0]
                if len(meshes) == 1
                else trimesh.util.concatenate(meshes)
            )
        else:
            loaded = solid_to_trimesh(shape, deflection=deflection)
    else:
        loaded = trimesh.load(str(mesh_path), force="mesh")
        if isinstance(loaded, trimesh.Scene):
            loaded = loaded.dump(concatenate=True)

    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
        raise ValueError(f"Scan file {mesh_path} did not contain a valid triangle mesh.")
    return apply_scan_transform(loaded, rotation_deg=rotation_deg, translation=translation)


def inspect_scan(path: str | Path) -> ScanSummary:
    """Inspect a 3D scan mesh and return bounding box, centroid, and watertightness."""
    mesh_path = Path(path)
    mesh = load_scan_mesh(mesh_path)
    b_min = tuple(round(float(v), 4) for v in mesh.bounds[0])
    b_max = tuple(round(float(v), 4) for v in mesh.bounds[1])
    extents = tuple(round(float(v), 4) for v in mesh.extents)
    centroid = tuple(round(float(v), 4) for v in mesh.centroid)
    watertight = bool(mesh.is_watertight)
    vol = round(float(abs(mesh.volume)), 4) if watertight else None
    return ScanSummary(
        file_path=str(mesh_path),
        vertex_count=int(len(mesh.vertices)),
        face_count=int(len(mesh.faces)),
        bbox_min=(b_min[0], b_min[1], b_min[2]),
        bbox_max=(b_max[0], b_max[1], b_max[2]),
        extents_mm=(extents[0], extents[1], extents[2]),
        centroid=(centroid[0], centroid[1], centroid[2]),
        is_watertight=watertight,
        volume_mm3=vol,
    )


def solid_to_trimesh(shape: Part | Solid, deflection: float = 0.25) -> trimesh.Trimesh:
    """Tessellate a build123d solid into an in-memory trimesh.Trimesh."""
    verts, tris = shape.tessellate(deflection)
    v_arr = np.asarray([[float(v.X), float(v.Y), float(v.Z)] for v in verts], dtype=float)
    f_arr = np.asarray(tris, dtype=np.int64)
    return trimesh.Trimesh(vertices=v_arr, faces=f_arr, process=True)


def _filter_outside_contact_zones(
    points: np.ndarray, contact_zones: list[ContactZone]
) -> np.ndarray:
    if len(points) == 0 or not contact_zones:
        return points
    keep = np.ones(len(points), dtype=bool)
    for zone in contact_zones:
        center = np.asarray(zone.center, dtype=float)
        dists = np.linalg.norm(points - center, axis=1)
        keep &= dists > float(zone.radius)
    return points[keep]


def _sample_mesh_points(mesh: trimesh.Trimesh, sample_count: int) -> np.ndarray:
    if len(mesh.faces) == 0:
        return np.empty((0, 3), dtype=float)
    sampled, _ = trimesh.sample.sample_surface(mesh, sample_count)
    return np.vstack([np.asarray(mesh.vertices, dtype=float), sampled])


def check_scan_clearance_gate(
    parts: dict[str, Part | Solid],
    scan_path: str | Path,
    min_clearance_mm: float = 3.0,
    contact_zones: list[ContactZone] | None = None,
    strict: bool = False,
    sample_count: int = 1200,
    scan_rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scan_translation: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> GateResult:
    """Run Gate 3: collision and minimum clearance check against a 3D scan mesh."""
    gate_name = "Gate 3: 3D Scan Clearance & Keep-Out"
    zones = contact_zones or []
    scan_mesh = load_scan_mesh(
        scan_path,
        rotation_deg=scan_rotation_deg,
        translation=scan_translation,
    )
    scan_watertight = bool(scan_mesh.is_watertight)
    scan_bounds = scan_mesh.bounds

    # Pre-sample scan surface once for symmetric obstacle-inside-part checks
    scan_sample_count = max(sample_count, min(4000, len(scan_mesh.faces) * 2))
    scan_surface_pts = _filter_outside_contact_zones(
        _sample_mesh_points(scan_mesh, scan_sample_count), zones
    )

    findings: list[Finding] = []
    collision_points_all: list[list[float]] = []
    part_summaries: dict[str, dict[str, Any]] = {}

    for part_name, shape in parts.items():
        part_mesh = solid_to_trimesh(shape)
        part_pts = _filter_outside_contact_zones(
            _sample_mesh_points(part_mesh, sample_count), zones
        )
        if len(part_pts) == 0:
            part_summaries[part_name] = {
                "min_distance_mm": None,
                "penetration_count": 0,
            }
            continue

        # Direction A: part surface points -> scan mesh
        _, dists, _ = trimesh.proximity.closest_point(scan_mesh, part_pts)

        penetrating_pts: list[np.ndarray] = []
        if scan_watertight:
            pad = 1e-3
            in_bbox = (
                (part_pts[:, 0] >= scan_bounds[0][0] - pad)
                & (part_pts[:, 0] <= scan_bounds[1][0] + pad)
                & (part_pts[:, 1] >= scan_bounds[0][1] - pad)
                & (part_pts[:, 1] <= scan_bounds[1][1] + pad)
                & (part_pts[:, 2] >= scan_bounds[0][2] - pad)
                & (part_pts[:, 2] <= scan_bounds[1][2] + pad)
            )
            if np.any(in_bbox):
                bbox_pts = part_pts[in_bbox]
                inside_scan = scan_mesh.contains(bbox_pts)
                if np.any(inside_scan):
                    penetrating_pts.append(bbox_pts[inside_scan])

        # Treat direct surface contact outside contact_zones (dist <= 1e-2) as collision
        touching_mask = dists <= 1e-2
        if np.any(touching_mask):
            penetrating_pts.append(part_pts[touching_mask])

        # Direction B: scan surface points inside watertight part solid
        if len(scan_surface_pts) > 0 and part_mesh.is_watertight:
            pb = part_mesh.bounds
            pad = 1e-3
            in_pb = (
                (scan_surface_pts[:, 0] >= pb[0][0] - pad)
                & (scan_surface_pts[:, 0] <= pb[1][0] + pad)
                & (scan_surface_pts[:, 1] >= pb[0][1] - pad)
                & (scan_surface_pts[:, 1] <= pb[1][1] + pad)
                & (scan_surface_pts[:, 2] >= pb[0][2] - pad)
                & (scan_surface_pts[:, 2] <= pb[1][2] + pad)
            )
            if np.any(in_pb):
                cand = scan_surface_pts[in_pb]
                inside_part = part_mesh.contains(cand)
                if np.any(inside_part):
                    penetrating_pts.append(cand[inside_part])

        if penetrating_pts:
            all_pen = np.vstack(penetrating_pts)
            pen_count = int(len(all_pen))
            centroid = tuple(round(float(v), 3) for v in np.mean(all_pen, axis=0))
            step = max(1, pen_count // 25)
            sampled_cols = [
                [round(float(x), 3) for x in pt] for pt in all_pen[::step][:25]
            ]
            collision_points_all.extend(sampled_cols)
            part_summaries[part_name] = {
                "min_distance_mm": 0.0,
                "penetration_count": pen_count,
                "collision_center": list(centroid),
            }
            findings.append(
                Finding(
                    gate=gate_name,
                    severity="FAIL",
                    message=(
                        f"Scan collision detected on '{part_name}': {pen_count} penetrating/touching "
                        f"sample points outside contact_zones around center {centroid}."
                    ),
                    details={
                        "code": "SCAN_COLLISION",
                        "part": part_name,
                        "penetration_count": pen_count,
                        "collision_center": centroid,
                    },
                )
            )
            continue

        min_idx = int(np.argmin(dists))
        min_dist = float(dists[min_idx])
        closest_pt = tuple(round(float(v), 3) for v in part_pts[min_idx])
        part_summaries[part_name] = {
            "min_distance_mm": round(min_dist, 4),
            "penetration_count": 0,
            "closest_point": list(closest_pt),
        }

        if min_dist < min_clearance_mm:
            sev: Severity = "FAIL" if strict else "WARNING"
            findings.append(
                Finding(
                    gate=gate_name,
                    severity=sev,
                    message=(
                        f"Scan clearance violation on '{part_name}': minimum distance "
                        f"{min_dist:.2f} mm < {min_clearance_mm:.2f} mm near {closest_pt}."
                    ),
                    details={
                        "code": "SCAN_CLEARANCE_LOW",
                        "part": part_name,
                        "min_distance_mm": round(min_dist, 4),
                        "required_clearance_mm": min_clearance_mm,
                        "closest_point": closest_pt,
                    },
                )
            )

    has_fail = any(f.severity == "FAIL" for f in findings)
    if not findings:
        findings.append(
            Finding(
                gate=gate_name,
                severity="PASS",
                message=(
                    f"All parts maintain >= {min_clearance_mm:.2f} mm clearance from scan "
                    f"outside {len(zones)} contact zone(s)."
                ),
            )
        )

    return GateResult(
        name=gate_name,
        passed=not has_fail,
        findings=findings,
        metadata={
            "scan_path": str(scan_path),
            "min_clearance_mm": min_clearance_mm,
            "contact_zones_count": len(zones),
            "parts": part_summaries,
            "collision_points": collision_points_all,
        },
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cad-inspect-scan",
        description="Inspect a 3D scan mesh (.stl/.obj/.ply) and print JSON geometry summary.",
    )
    parser.add_argument(
        "mesh", type=Path, help="Path to 3D scan/reference file (.stl/.obj/.ply/.step/.stp)"
    )
    args = parser.parse_args(argv)

    try:
        summary = inspect_scan(args.mesh)
    except Exception as exc:
        print(f"ERROR inspecting scan {args.mesh}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary.to_dict(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
