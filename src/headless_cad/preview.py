"""Pure headless 2x2 supervisor preview PNG renderer using matplotlib Agg."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from headless_cad.design_api import DesignBundle
from headless_cad.scan_verify import load_scan_mesh, solid_to_trimesh
from headless_cad.verify import VerificationReport

_PART_PALETTE = (
    ("#2b7bba", "#164266"),
    ("#d96b27", "#7d380e"),
    ("#2f9e44", "#185926"),
    ("#7b4ea3", "#412459"),
    ("#c92a6a", "#6e1138"),
)


def _decimate_triangles_for_plot(
    verts: np.ndarray, faces: np.ndarray, max_faces: int = 20000
) -> np.ndarray:
    if len(faces) > max_faces:
        step = max(1, len(faces) // max_faces)
        faces = faces[::step]
    return verts[faces]


def render_preview_png(
    bundle: DesignBundle,
    out_path: str | Path,
    verification_report: VerificationReport | None = None,
) -> Path:
    """Render a 2x2 (Front, Top, Right, Isometric) ortho PNG preview without GUI."""
    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    fig = plt.figure(figsize=(12, 9), dpi=150)
    fig.patch.set_facecolor("#ffffff")

    views = [
        ("Front (X-Z)", 0.0, -90.0),
        ("Top (X-Y)", 90.0, -90.0),
        ("Right (Y-Z)", 0.0, 0.0),
        ("Isometric", 28.0, -52.0),
    ]

    # Pre-tessellate all parts and collect overall bounds
    part_meshes: list[tuple[str, np.ndarray, np.ndarray, tuple[float, float, float]]] = []
    all_pts: list[np.ndarray] = []

    for name, shape in bundle.parts.items():
        mesh = solid_to_trimesh(shape, deflection=0.6)
        bb = shape.bounding_box()
        dims = (float(bb.size.X), float(bb.size.Y), float(bb.size.Z))
        verts = np.asarray(mesh.vertices, dtype=float)
        faces = np.asarray(mesh.faces, dtype=np.int64)
        part_meshes.append((name, verts, faces, dims))
        if len(verts) > 0:
            all_pts.append(verts)

    scan_tris: np.ndarray | None = None
    scan_label: str | None = None
    if bundle.scan_path is not None and Path(bundle.scan_path).exists():
        scan_path_obj = Path(bundle.scan_path)
        scan_label = scan_path_obj.name
        scan_mesh = load_scan_mesh(
            scan_path_obj,
            deflection=0.6,
            rotation_deg=bundle.scan_rotation_deg,
            translation=bundle.scan_translation,
        )
        s_verts = np.asarray(scan_mesh.vertices, dtype=float)
        s_faces = np.asarray(scan_mesh.faces, dtype=np.int64)
        scan_tris = _decimate_triangles_for_plot(s_verts, s_faces, max_faces=20000)
        if len(s_verts) > 0:
            all_pts.append(s_verts)

    # Collect collision points from Gate 2 and Gate 3 (if failed)
    collision_pts: list[list[float]] = []
    if verification_report is not None:
        g2_issues = verification_report.gate2_interference.metadata.get("issues", [])
        for iss in g2_issues:
            c = iss.get("center")
            if c:
                collision_pts.append([float(c[0]), float(c[1]), float(c[2])])
        if verification_report.gate3_scan is not None:
            g3_pts = verification_report.gate3_scan.metadata.get("collision_points", [])
            for pt in g3_pts:
                collision_pts.append([float(pt[0]), float(pt[1]), float(pt[2])])

    if all_pts:
        stacked = np.vstack(all_pts)
        b_min = stacked.min(axis=0)
        b_max = stacked.max(axis=0)
        center = 0.5 * (b_min + b_max)
        half_span = max(float(np.max(b_max - b_min)) * 0.55, 10.0)
    else:
        center = np.zeros(3)
        half_span = 25.0

    col_arr = np.asarray(collision_pts, dtype=float) if collision_pts else None

    for idx, (title, elev, azim) in enumerate(views, start=1):
        ax = fig.add_subplot(2, 2, idx, projection="3d")
        ax.set_proj_type("ortho")
        ax.view_init(elev=elev, azim=azim)
        ax.set_facecolor("#f8f9fa")

        has_scan = scan_tris is not None and len(scan_tris) > 0
        if has_scan:
            scan_poly = Poly3DCollection(
                scan_tris,
                facecolors="#2b8a3e",
                edgecolors="#1b5e20",
                linewidths=0.12,
                alpha=0.65,
            )
            ax.add_collection3d(scan_poly)

        part_alpha = 0.35 if has_scan else 0.88
        for p_idx, (p_name, verts, faces, dims) in enumerate(part_meshes):
            face_col, edge_col = _PART_PALETTE[p_idx % len(_PART_PALETTE)]
            tris = _decimate_triangles_for_plot(verts, faces, max_faces=20000)
            poly = Poly3DCollection(
                tris,
                facecolors=face_col,
                edgecolors=edge_col,
                linewidths=0.15,
                alpha=part_alpha,
            )
            ax.add_collection3d(poly)

        if col_arr is not None and len(col_arr) > 0:
            ax.scatter(
                col_arr[:, 0],
                col_arr[:, 1],
                col_arr[:, 2],
                c="#ff1111",
                s=45,
                marker="o",
                edgecolors="#660000",
                linewidths=0.8,
                depthshade=False,
                zorder=10,
            )

        ax.set_xlim(center[0] - half_span, center[0] + half_span)
        ax.set_ylim(center[1] - half_span, center[1] + half_span)
        ax.set_zlim(center[2] - half_span, center[2] + half_span)
        try:
            ax.set_box_aspect((1.0, 1.0, 1.0))
        except Exception:
            pass
        ax.set_xlabel("X", fontsize=7, labelpad=1)
        ax.set_ylabel("Y", fontsize=7, labelpad=1)
        ax.set_zlabel("Z", fontsize=7, labelpad=1)
        ax.tick_params(labelsize=6)
        if title.startswith("Front"):
            ax.set_yticks([])
            ax.set_ylabel("")
        elif title.startswith("Top"):
            ax.set_zticks([])
            ax.set_zlabel("")
        elif title.startswith("Right"):
            ax.set_xticks([])
            ax.set_xlabel("")
        ax.set_title(title, fontsize=9, fontweight="bold", pad=4)

    status = (
        "PASS"
        if verification_report and verification_report.passed
        else ("COLLISION / FAIL" if verification_report else "PREVIEW")
    )
    status_color = "#1b7a2f" if status == "PASS" else "#c92a2a"
    part_legend = "  |  ".join(
        f"{name} ({dims[0]:.1f}x{dims[1]:.1f}x{dims[2]:.1f} mm)"
        for name, _, _, dims in part_meshes
    )
    if scan_label:
        part_legend += f"  |  Scan: {scan_label}"
    fig.suptitle(
        f"{bundle.project} [{bundle.process.upper()} | {bundle.material}] — {status}",
        fontsize=11,
        fontweight="bold",
        color=status_color,
        y=0.98,
    )
    fig.text(
        0.5,
        0.015,
        part_legend,
        ha="center",
        fontsize=8,
        color="#222222",
    )
    plt.tight_layout(rect=[0.01, 0.03, 0.99, 0.95])
    fig.savefig(str(out_file), dpi=150)
    plt.close(fig)
    return out_file


def render_part_previews(
    bundle: DesignBundle,
    out_dir: str | Path,
    verification_report: VerificationReport | None = None,
) -> dict[str, Path]:
    """Render an individual 2x2 opaque preview PNG for each part under parts/."""
    parts_dir = Path(out_dir) / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, Path] = {}

    views = [
        ("Front (X-Z)", 0.0, -90.0),
        ("Top (X-Y)", 90.0, -90.0),
        ("Right (Y-Z)", 0.0, 0.0),
        ("Isometric", 28.0, -52.0),
    ]
    status = (
        "PASS"
        if verification_report and verification_report.passed
        else ("FAIL" if verification_report else "PREVIEW")
    )
    status_color = "#1b7a2f" if status == "PASS" else "#c92a2a"

    for p_idx, (part_name, shape) in enumerate(bundle.parts.items()):
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", part_name)
        out_file = parts_dir / f"{safe_name}_preview.png"

        mesh = solid_to_trimesh(shape, deflection=0.5)
        bb = shape.bounding_box()
        dims = (float(bb.size.X), float(bb.size.Y), float(bb.size.Z))
        verts = np.asarray(mesh.vertices, dtype=float)
        faces = np.asarray(mesh.faces, dtype=np.int64)
        tris = _decimate_triangles_for_plot(verts, faces, max_faces=20000)

        if len(verts) > 0:
            b_min = verts.min(axis=0)
            b_max = verts.max(axis=0)
            center = 0.5 * (b_min + b_max)
            half_span = max(float(np.max(b_max - b_min)) * 0.55, 8.0)
        else:
            center = np.zeros(3)
            half_span = 20.0

        face_col, edge_col = _PART_PALETTE[p_idx % len(_PART_PALETTE)]

        fig = plt.figure(figsize=(12, 9), dpi=150)
        fig.patch.set_facecolor("#ffffff")
        for idx, (title, elev, azim) in enumerate(views, start=1):
            ax = fig.add_subplot(2, 2, idx, projection="3d")
            ax.set_proj_type("ortho")
            ax.view_init(elev=elev, azim=azim)
            ax.set_facecolor("#f8f9fa")

            poly = Poly3DCollection(
                tris,
                facecolors=face_col,
                edgecolors=edge_col,
                linewidths=0.18,
                alpha=0.92,
            )
            ax.add_collection3d(poly)

            ax.set_xlim(center[0] - half_span, center[0] + half_span)
            ax.set_ylim(center[1] - half_span, center[1] + half_span)
            ax.set_zlim(center[2] - half_span, center[2] + half_span)
            try:
                ax.set_box_aspect((1.0, 1.0, 1.0))
            except Exception:
                pass
            ax.set_xlabel("X", fontsize=7, labelpad=1)
            ax.set_ylabel("Y", fontsize=7, labelpad=1)
            ax.set_zlabel("Z", fontsize=7, labelpad=1)
            ax.tick_params(labelsize=6)
            if title.startswith("Front"):
                ax.set_yticks([])
                ax.set_ylabel("")
            elif title.startswith("Top"):
                ax.set_zticks([])
                ax.set_zlabel("")
            elif title.startswith("Right"):
                ax.set_xticks([])
                ax.set_xlabel("")
            ax.set_title(title, fontsize=9, fontweight="bold", pad=4)

        fig.suptitle(
            f"{bundle.project} :: {part_name} [{bundle.process.upper()} | {bundle.material}] — {status}",
            fontsize=11,
            fontweight="bold",
            color=status_color,
            y=0.98,
        )
        fig.text(
            0.5,
            0.015,
            f"Bounding Box: {dims[0]:.1f} x {dims[1]:.1f} x {dims[2]:.1f} mm  |  "
            f"Z: [{float(bb.min.Z):.2f}, {float(bb.max.Z):.2f}] mm",
            ha="center",
            fontsize=8,
            color="#222222",
        )
        plt.tight_layout(rect=[0.01, 0.03, 0.99, 0.95])
        fig.savefig(str(out_file), dpi=150)
        plt.close(fig)
        outputs[part_name] = out_file

    return outputs
