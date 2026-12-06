"""Tests for v0.2 Clarification-First intake gate (`intake.py` & `cad-check-brief`)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

from headless_cad.intake import check_brief_dict


def _valid_brief() -> dict:
    return {
        "project": "engine_mount_pair",
        "part_count_and_roles": {
            "count": 2,
            "roles": [
                {"name": "mount_left", "role": "Left chassis-to-engine bracket"},
                {"name": "mount_right", "role": "Right chassis-to-engine bracket"},
            ],
        },
        "process": "cnc",
        "material": "Aluminum 6061-T6",
        "envelope_and_thickness": {
            "width_mm": 56.0,
            "depth_mm": 80.0,
            "height_mm": 90.0,
            "thickness_mm": 12.0,
        },
        "mounting_interfaces": [
            {
                "name": "chassis_bolts",
                "thread_or_diameter": "M8",
                "kind": "clearance",
                "spacing_or_coords": "28 mm pitch on Z=0 flange",
            }
        ],
        "scan_reference": {
            "has_scan": True,
            "file_path": "scans/engine_bay.stl",
            "units": "mm",
            "min_clearance_mm": 3.0,
            "contact_zone_description": "Chassis pad Z=0 and engine pad Y=65",
        },
    }


def test_complete_brief_passes_intake_gate() -> None:
    res = check_brief_dict(_valid_brief())
    assert res.passed is True
    assert res.missing_fields == []
    assert res.missing_questions == []


def test_incomplete_and_tbd_brief_is_blocked_with_questions() -> None:
    brief = {
        "project": "vague_bracket",
        "part_count_and_roles": {"count": 1, "roles": []},
        "process": "cnc",
        "material": "TBD",
        "envelope_and_thickness": {
            "width_mm": 60.0,
            "depth_mm": 40.0,
            "height_mm": None,
            "thickness_mm": "待確認",
        },
        "mounting_interfaces": [],
        "scan_reference": {"has_scan": True, "file_path": "TBD"},
    }
    res = check_brief_dict(brief)
    assert res.passed is False
    assert "material" in res.missing_fields
    assert "envelope_and_thickness.height_mm" in res.missing_fields
    assert "envelope_and_thickness.thickness_mm" in res.missing_fields
    assert "mounting_interfaces" in res.missing_fields
    assert "scan_reference.file_path" in res.missing_fields
    assert len(res.missing_questions) >= 5


def test_sheet_metal_6061_emits_warning_in_intake() -> None:
    brief = _valid_brief()
    brief["process"] = "sheet_metal"
    brief["material"] = "Aluminum 6061-T6"
    brief["scan_reference"] = {"has_scan": False}
    res = check_brief_dict(brief)
    assert res.passed is True
    assert any("5052" in w or "6061" in w for w in res.warnings)


def test_cad_check_brief_cli_exit_codes(tmp_path: Path) -> None:
    good_path = tmp_path / "good_brief.yaml"
    good_path.write_text(yaml.safe_dump(_valid_brief()), encoding="utf-8")
    proc_ok = subprocess.run(
        [sys.executable, "-m", "headless_cad.intake", str(good_path), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0
    assert json.loads(proc_ok.stdout)["passed"] is True

    bad_brief = _valid_brief()
    bad_brief["envelope_and_thickness"]["thickness_mm"] = "TBD"
    bad_path = tmp_path / "bad_brief.yaml"
    bad_path.write_text(yaml.safe_dump(bad_brief), encoding="utf-8")
    proc_fail = subprocess.run(
        [sys.executable, "-m", "headless_cad.intake", str(bad_path), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_fail.returncode == 1
    payload = json.loads(proc_fail.stdout)
    assert payload["passed"] is False
    assert "envelope_and_thickness.thickness_mm" in payload["missing_fields"]
