"""Command-line entry points (`cad-build` and `cad-run`) for headless-cad."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from headless_cad.builder import build_assembly, export_step_file, export_stl_file
from headless_cad.design_api import (
    DesignBundle,
    bundle_from_spec,
    export_bundle_3d,
    load_design_module,
)
from headless_cad.drawing import generate_bundle_drawings, generate_drawings
from headless_cad.preview import render_part_previews, render_preview_png
from headless_cad.schema import load_spec
from headless_cad.verify import run_bundle_verification, run_verification


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cad-build",
        description="Build 3D STEP/STL models and 2D engineering drawings from a spec.yaml.",
    )
    parser.add_argument(
        "spec",
        type=Path,
        help="Path to input spec.yaml file.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("build"),
        help="Output directory (default: build/).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat non-preferred ISO threads (e.g. M7, M9) as FAIL instead of WARNING.",
    )
    parser.add_argument(
        "--no-dxf",
        action="store_true",
        help="Skip DXF export (still exports STEP, STL, SVG, and PDF).",
    )
    parser.add_argument(
        "--export-on-fail",
        action="store_true",
        help="Still export artifacts for debugging when verification fails (still exits non-zero).",
    )
    return parser


def build_run_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cad-run",
        description="Unified v0.2 runner for design.py scripts or spec.yaml files.",
    )
    parser.add_argument(
        "target",
        type=Path,
        help="Path to design.py script or spec.yaml file.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("build"),
        help="Output directory (default: build/).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings (non-preferred threads, tight scan clearance, tool access) as FAIL.",
    )
    parser.add_argument(
        "--no-dxf",
        action="store_true",
        help="Skip DXF export.",
    )
    parser.add_argument(
        "--skip-drawing",
        action="store_true",
        help="Skip 2D SVG/PDF/DXF drawing generation (still renders preview.png).",
    )
    parser.add_argument(
        "--export-on-fail",
        action="store_true",
        help="Still export STEP/STL/drawings for debugging when verification fails (exits non-zero).",
    )
    return parser


def run_pipeline(
    spec_path: Path,
    out_dir: Path,
    strict: bool = False,
    export_dxf_flag: bool = True,
    export_on_fail: bool = False,
) -> int:
    """Execute the v0.1 spec.yaml pipeline and return process exit code."""
    spec = load_spec(spec_path)
    build_result = build_assembly(spec)
    report = run_verification(spec, build_result, strict=strict)

    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "verification_report.json"
    report_path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print(report.format_summary())
    print(f"Report written: {report_path}")

    if not report.passed and not export_on_fail:
        print(
            "BUILD BLOCKED: Verification gates failed. "
            "Manufacturing outputs were not exported.",
            file=sys.stderr,
        )
        return 1

    step_path = export_step_file(build_result, out_dir / f"{spec.project}.step")
    stl_path = export_stl_file(build_result, out_dir / f"{spec.project}.stl")
    drawings = generate_drawings(
        build_result,
        out_dir,
        verification_report=report,
        export_dxf_flag=export_dxf_flag,
    )

    print(f"Exported STEP: {step_path}")
    print(f"Exported STL:  {stl_path}")
    for fmt, path in drawings.items():
        print(f"Exported {fmt.upper()}:  {path}")

    if not report.passed:
        print(
            "BUILD FAILED: Verification gates failed (artifacts exported via --export-on-fail).",
            file=sys.stderr,
        )
        return 1
    return 0


def run_design_pipeline(
    target: Path,
    out_dir: Path,
    strict: bool = False,
    export_dxf_flag: bool = True,
    skip_drawing: bool = False,
    export_on_fail: bool = False,
) -> int:
    """Execute the unified v0.2/v0.2.1 pipeline for a design.py or spec.yaml input."""
    suffix = target.suffix.lower()
    if suffix == ".py":
        bundle: DesignBundle = load_design_module(target)
    elif suffix in (".yaml", ".yml"):
        spec = load_spec(target)
        build_res = build_assembly(spec)
        bundle = bundle_from_spec(spec, build_res)
    else:
        raise ValueError(
            f"Unsupported input file extension {target.suffix!r}; expected .py or .yaml/.yml"
        )

    report = run_bundle_verification(bundle, strict=strict)

    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "verification_report.json"
    report_path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Always render preview.png (and per-part previews for multi-part assemblies)
    preview_path = render_preview_png(
        bundle, out_dir / "preview.png", verification_report=report
    )
    part_previews: dict[str, Path] = {}
    if len(bundle.parts) > 1:
        part_previews = render_part_previews(
            bundle, out_dir, verification_report=report
        )

    print(report.format_summary())
    print(f"Report written:  {report_path}")
    print(f"Preview written: {preview_path}")
    for p_name, p_prev in part_previews.items():
        print(f"Part preview ({p_name}): {p_prev}")

    if not report.passed and not export_on_fail:
        print(
            "BUILD BLOCKED: Verification gates failed. "
            "Manufacturing outputs were not exported (see preview.png & verification_report.json).",
            file=sys.stderr,
        )
        return 1

    exports_3d = export_bundle_3d(bundle, out_dir)
    print(f"Exported STEP (Assembly): {exports_3d['assembly_step']}")
    print(f"Exported STL  (Assembly): {exports_3d['assembly_stl']}")
    for p_name, p_paths in exports_3d["parts"].items():
        print(f"Exported Part '{p_name}': {p_paths['step']} | {p_paths['stl']}")

    if not skip_drawing:
        drawings = generate_bundle_drawings(
            bundle,
            out_dir,
            verification_report=report,
            export_dxf_flag=export_dxf_flag,
        )
        print(f"Exported PDF ({drawings['page_count']} pages): {drawings['pdf']}")
        print(f"Exported SVG: {drawings['svg']}")
        if "dxf" in drawings:
            print(f"Exported DXF: {drawings['dxf']}")
        for p_name, flat_p in drawings.get("flat_dxfs", {}).items():
            print(f"Exported Flat DXF ({p_name}): {flat_p}")

    if not report.passed:
        print(
            "BUILD FAILED: Verification gates failed (artifacts exported via --export-on-fail).",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        return run_pipeline(
            spec_path=args.spec,
            out_dir=args.out,
            strict=args.strict,
            export_dxf_flag=not args.no_dxf,
            export_on_fail=args.export_on_fail,
        )
    except Exception as exc:  # pragma: no cover - defensive CLI error handling
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def main_run(argv: Sequence[str] | None = None) -> int:
    parser = build_run_arg_parser()
    args = parser.parse_args(argv)
    try:
        return run_design_pipeline(
            target=args.target,
            out_dir=args.out,
            strict=args.strict,
            export_dxf_flag=not args.no_dxf,
            skip_drawing=args.skip_drawing,
            export_on_fail=args.export_on_fail,
        )
    except Exception as exc:  # pragma: no cover - defensive CLI error handling
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
