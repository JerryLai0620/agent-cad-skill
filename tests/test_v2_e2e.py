"""End-to-end tests for v0.2/v0.2.1 CLI commands (`cad-doctor` and `cad-run`)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ENGINE_MOUNT_SCRIPT = REPO_ROOT / "examples" / "engine_mount_pair.py"
EXAMPLE_SPEC = REPO_ROOT / "specs" / "example_bracket.yaml"


def _run_module(module: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cad_doctor_passes_in_headless_env() -> None:
    proc = _run_module("headless_cad.doctor")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Overall status: PASS" in proc.stdout
    assert "[OK] build123d" in proc.stdout
    assert "[OK] matplotlib" in proc.stdout


def test_cad_run_engine_mount_pair_exports_all_v2_deliverables(tmp_path: Path) -> None:
    out_dir = tmp_path / "build_v2"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from headless_cad.cli import main_run; sys.exit(main_run(sys.argv[1:]))",
            str(ENGINE_MOUNT_SCRIPT),
            "--out",
            str(out_dir),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"

    # Assembly & per-part outputs
    for f in (
        out_dir / "engine_mount_pair.step",
        out_dir / "engine_mount_pair.stl",
        out_dir / "engine_mount_pair.pdf",
        out_dir / "engine_mount_pair.svg",
        out_dir / "engine_mount_pair.dxf",
        out_dir / "preview.png",
        out_dir / "verification_report.json",
        out_dir / "parts" / "mount_left.step",
        out_dir / "parts" / "mount_left.stl",
        out_dir / "parts" / "mount_right.step",
        out_dir / "parts" / "mount_right.stl",
    ):
        assert f.exists(), f"Missing v0.2 artifact: {f}"
        assert f.stat().st_size > 0, f"Empty v0.2 artifact: {f}"

    # Verify PNG magic header
    assert (out_dir / "preview.png").read_bytes().startswith(b"\x89PNG")

    # Verify multi-page PDF has 3 pages (Assembly + mount_left + mount_right)
    pdf_bytes = (out_dir / "engine_mount_pair.pdf").read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"/Count 3" in pdf_bytes

    # Verify JSON report has Gates 1..4
    report = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["gate1_standards"]["passed"] is True
    assert report["gate2_interference"]["passed"] is True
    assert report["gate3_scan"]["passed"] is True
    assert report["gate4_dfm"]["passed"] is True


def test_cad_run_blocks_step_but_renders_preview_on_collision(tmp_path: Path) -> None:
    bad_design = tmp_path / "bad_design.py"
    bad_design.write_text(
        """
from build123d import Align, Box, Pos
from headless_cad.design_api import DesignBundle

def build() -> DesignBundle:
    a = Box(20, 20, 20, align=(Align.MIN, Align.MIN, Align.MIN))
    b = Box(20, 20, 20, align=(Align.MIN, Align.MIN, Align.MIN)).moved(Pos(10, 0, 0))
    return DesignBundle(project="bad_pair", parts={"a": a, "b": b})
""",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out_bad"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from headless_cad.cli import main_run; sys.exit(main_run(sys.argv[1:]))",
            str(bad_design),
            "--out",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "BUILD BLOCKED" in proc.stderr
    assert (out_dir / "preview.png").exists()
    assert (out_dir / "verification_report.json").exists()
    assert not (out_dir / "bad_pair.step").exists()
    assert not (out_dir / "bad_pair.pdf").exists()


def test_cad_run_accepts_v01_spec_yaml_backward_compat(tmp_path: Path) -> None:
    out_dir = tmp_path / "yaml_compat"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from headless_cad.cli import main_run; sys.exit(main_run(sys.argv[1:]))",
            str(EXAMPLE_SPEC),
            "--out",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (out_dir / "preview.png").exists()
    assert (out_dir / "parts" / "base_bracket.step").exists()
    assert (out_dir / "parts" / "mating_spacer.step").exists()
    assert b"/Count 3" in (out_dir / "example_bracket.pdf").read_bytes()
