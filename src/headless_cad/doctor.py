"""Environment diagnostic CLI (`cad-doctor`) for headless-cad."""

from __future__ import annotations

import importlib.metadata as importlib_metadata
import os
import platform
import sys
import tempfile
from pathlib import Path
from typing import Sequence

_REQUIRED_PACKAGES = (
    "build123d",
    "cadquery-ocp-novtk",
    "pydantic",
    "pyyaml",
    "ezdxf",
    "svgwrite",
    "reportlab",
    "trimesh",
    "rtree",
    "scipy",
    "matplotlib",
    "pytest",
)


def _pkg_version(name: str) -> str:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return "MISSING"


def run_diagnostics() -> tuple[bool, list[str]]:
    """Run environment version checks and headless CAD/render self-tests."""
    lines: list[str] = [
        "=== headless-cad Doctor ===",
        f"OS:       {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python:   {sys.version.split()[0]} ({sys.executable})",
        "Packages:",
    ]

    all_ok = True
    for pkg in _REQUIRED_PACKAGES:
        ver = _pkg_version(pkg)
        if ver == "MISSING" and pkg != "pytest":
            all_ok = False
        lines.append(f"  - {pkg:<22} {ver}")

    lines.append("Self-checks:")

    # 1. Headless build123d STEP + tessellate check
    try:
        from build123d import Box, export_step

        with tempfile.TemporaryDirectory() as tmp:
            step_path = Path(tmp) / "doctor_probe.step"
            b = Box(10.0, 10.0, 10.0)
            export_step(b, str(step_path))
            verts, tris = b.tessellate(0.5)
            if not step_path.exists() or step_path.stat().st_size == 0 or not tris:
                raise RuntimeError("STEP or tessellation output was empty")
            lines.append(
                f"  [OK] build123d headless STEP export & tessellation "
                f"({step_path.stat().st_size} bytes, {len(verts)} verts)"
            )
    except Exception as exc:
        all_ok = False
        lines.append(f"  [FAIL] build123d headless check: {exc}")

    # 2. Headless matplotlib Agg PNG render check
    try:
        os.environ.setdefault("MPLBACKEND", "Agg")
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        with tempfile.TemporaryDirectory() as tmp:
            png_path = Path(tmp) / "doctor_probe.png"
            fig = plt.figure(figsize=(2, 2), dpi=72)
            ax = fig.add_subplot(111, projection="3d")
            ax.plot([0, 1], [0, 1], [0, 1])
            fig.savefig(str(png_path))
            plt.close(fig)
            if not png_path.exists() or png_path.stat().st_size == 0:
                raise RuntimeError("PNG output was empty")
            lines.append(
                f"  [OK] matplotlib headless Agg 3D render "
                f"(backend={matplotlib.get_backend()}, {png_path.stat().st_size} bytes)"
            )
    except Exception as exc:
        all_ok = False
        lines.append(f"  [FAIL] matplotlib headless render check: {exc}")

    lines.append(f"Overall status: {'PASS' if all_ok else 'FAIL'}")
    return all_ok, lines


def main(argv: Sequence[str] | None = None) -> int:
    del argv  # No flags currently needed
    ok, lines = run_diagnostics()
    for line in lines:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
