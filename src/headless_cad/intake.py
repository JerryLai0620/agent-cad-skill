"""Clarification-First intake gate (`intake.py` & `cad-check-brief`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Literal, Sequence

import yaml
from pydantic import BaseModel, Field

_TBD_MARKERS = {
    "",
    "tbd",
    "todo",
    "unknown",
    "n/a",
    "na",
    "none",
    "null",
    "?",
    "待確認",
    "待定",
    "未定",
    "不確定",
}

VALID_PROCESSES = ("cnc", "sheet_metal", "fdm_3dp")


def is_missing_or_tbd(value: Any) -> bool:
    """Return True if a field value is absent, empty, or marked as TBD."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in _TBD_MARKERS
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) == 0
    return False


class PartRoleBrief(BaseModel):
    name: str | None = None
    role: str | None = None


class EnvelopeBrief(BaseModel):
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    thickness_mm: float | None = None


class MountingInterfaceBrief(BaseModel):
    name: str | None = None
    thread_or_diameter: str | float | None = None
    kind: Literal["clearance", "tapped", "custom"] | str | None = None
    spacing_or_coords: str | list[float] | dict[str, Any] | None = None


class ScanReferenceBrief(BaseModel):
    has_scan: bool | None = None
    file_path: str | None = None
    units: str | None = None
    min_clearance_mm: float | None = None
    contact_zone_description: str | None = None


class DesignBrief(BaseModel):
    """Structured design brief checked before writing any design.py."""

    project: str | None = None
    part_count: int | None = None
    part_roles: list[PartRoleBrief | dict[str, Any]] = Field(default_factory=list)
    process: str | None = None
    material: str | None = None
    envelope_and_thickness: EnvelopeBrief | dict[str, Any] | None = None
    mounting_interfaces: list[MountingInterfaceBrief | dict[str, Any]] = Field(
        default_factory=list
    )
    scan_reference: ScanReferenceBrief | dict[str, Any] | None = None


class BriefCheckResult(BaseModel):
    """Validation result containing all missing items and clarifying questions."""

    passed: bool
    missing_fields: list[str] = Field(default_factory=list)
    missing_questions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _positive_number(val: Any) -> bool:
    if is_missing_or_tbd(val):
        return False
    try:
        return float(val) > 0.0
    except (TypeError, ValueError):
        return False


def check_brief_dict(data: dict[str, Any]) -> BriefCheckResult:
    """Validate a raw brief dictionary across all 5 mandatory clarification groups."""
    missing_fields: list[str] = []
    missing_questions: list[str] = []
    warnings: list[str] = []

    # 1. part_count_and_roles (supports either nested `part_count_and_roles` or flat keys)
    part_count_and_roles = data.get("part_count_and_roles")
    if isinstance(part_count_and_roles, dict):
        part_count = part_count_and_roles.get("count", part_count_and_roles.get("part_count"))
        part_roles = part_count_and_roles.get("roles", part_count_and_roles.get("parts", []))
    else:
        part_count = data.get("part_count")
        part_roles = data.get("part_roles", [])

    if is_missing_or_tbd(part_count) or not _positive_number(part_count):
        missing_fields.append("part_count_and_roles.count")
        missing_questions.append(
            "請確認這次需要設計幾個零件（例如：單件支架、或是左右對稱雙件 mounting）？"
        )
    if is_missing_or_tbd(part_roles) or not isinstance(part_roles, list):
        missing_fields.append("part_count_and_roles.roles")
        missing_questions.append(
            "請說明每個零件的名稱與功能角色（例如：mount_left 固定左側車架、mount_right 固定右側車架）。"
        )
    else:
        expected_n = int(float(part_count)) if _positive_number(part_count) else 1
        valid_roles = 0
        for idx, item in enumerate(part_roles):
            if isinstance(item, dict):
                if not is_missing_or_tbd(item.get("name")) and not is_missing_or_tbd(
                    item.get("role")
                ):
                    valid_roles += 1
                else:
                    missing_fields.append(f"part_count_and_roles.roles[{idx}]")
            elif isinstance(item, str) and not is_missing_or_tbd(item):
                valid_roles += 1
        if valid_roles < expected_n:
            missing_questions.append(
                f"目前僅確認 {valid_roles}/{expected_n} 個零件的角色定義，請補齊所有零件的名稱與用途。"
            )

    # 2. process & material
    process = data.get("process")
    material = data.get("material")
    if is_missing_or_tbd(process) or str(process).strip().lower() not in VALID_PROCESSES:
        missing_fields.append("process")
        missing_questions.append(
            "請確認目標製造工藝：`cnc`（CNC 切削）、`sheet_metal`（鈑金折彎）或 `fdm_3dp`（3D 打印）？"
        )
    if is_missing_or_tbd(material):
        missing_fields.append("material")
        missing_questions.append(
            "請確認預期材料（例如 Aluminum 6061-T6、Aluminum 5052-H32、SUS304 或 PETG）？"
        )

    if (
        not is_missing_or_tbd(process)
        and str(process).strip().lower() == "sheet_metal"
        and not is_missing_or_tbd(material)
    ):
        mat_lower = str(material).lower()
        if "6061" in mat_lower or "7075" in mat_lower:
            warnings.append(
                f"Material warning: '{material}' with process='sheet_metal' is prone to "
                "bend cracking; consider Aluminum 5052-H32, SUS304, or SPCC."
            )

    # 3. envelope_and_thickness
    env = data.get("envelope_and_thickness")
    if not isinstance(env, dict):
        missing_fields.append("envelope_and_thickness")
        missing_questions.append(
            "請確認零件的包絡尺寸（長×寬×高 mm）以及關鍵板厚／壁厚（thickness_mm）？"
        )
    else:
        for dim_key, label in (
            ("width_mm", "寬度 (width_mm)"),
            ("depth_mm", "深度 (depth_mm)"),
            ("height_mm", "高度 (height_mm)"),
            ("thickness_mm", "板厚／壁厚 (thickness_mm)"),
        ):
            if not _positive_number(env.get(dim_key)):
                missing_fields.append(f"envelope_and_thickness.{dim_key}")
                missing_questions.append(
                    f"請確認 {label} 的明確數值（mm，不可為 TBD）。"
                )

    # 4. mounting_interfaces
    mounts = data.get("mounting_interfaces")
    if is_missing_or_tbd(mounts) or not isinstance(mounts, list):
        missing_fields.append("mounting_interfaces")
        missing_questions.append(
            "請提供至少一組安裝介面規格：螺紋/孔徑（如 M6、M8、M10）、過孔或攻牙（clearance/tapped），以及孔心距或座標。"
        )
    else:
        for idx, m in enumerate(mounts):
            if not isinstance(m, dict):
                missing_fields.append(f"mounting_interfaces[{idx}]")
                missing_questions.append(
                    f"第 {idx + 1} 組安裝介面格式不完整，請補齊孔徑規格、類型與孔位座標/孔距。"
                )
                continue
            if is_missing_or_tbd(m.get("thread_or_diameter")):
                missing_fields.append(f"mounting_interfaces[{idx}].thread_or_diameter")
                missing_questions.append(
                    f"第 {idx + 1} 組安裝孔的螺紋或孔徑規格（如 M6/M8 或 Ø22.0）為何？"
                )
            if is_missing_or_tbd(m.get("kind")):
                missing_fields.append(f"mounting_interfaces[{idx}].kind")
                missing_questions.append(
                    f"第 {idx + 1} 組安裝孔屬於過孔（clearance）、攻牙孔（tapped）或機能孔（custom）？"
                )
            if is_missing_or_tbd(m.get("spacing_or_coords")):
                missing_fields.append(f"mounting_interfaces[{idx}].spacing_or_coords")
                missing_questions.append(
                    f"第 {idx + 1} 組安裝孔的孔心距或明確座標（mm）為何？"
                )

    # 5. scan_reference
    scan_ref = data.get("scan_reference")
    if not isinstance(scan_ref, dict) or scan_ref.get("has_scan") is None:
        missing_fields.append("scan_reference.has_scan")
        missing_questions.append(
            "請問是否有 3D 掃描或參考模型檔（.stl / .obj / .ply / .step / .stp）需要做避障檢查？（請明確回覆 true 或 false）"
        )
    elif bool(scan_ref.get("has_scan")):
        if is_missing_or_tbd(scan_ref.get("file_path")):
            missing_fields.append("scan_reference.file_path")
            missing_questions.append(
                "請提供 3D 掃描或參考模型檔的檔案路徑（.stl / .obj / .ply / .step / .stp）。"
            )
        if is_missing_or_tbd(scan_ref.get("units")) or str(scan_ref.get("units")).strip().lower() != "mm":
            missing_fields.append("scan_reference.units")
            missing_questions.append("請確認 3D 掃描檔座標單位是否已換算為 `mm`？")
        if not _positive_number(scan_ref.get("min_clearance_mm")):
            missing_fields.append("scan_reference.min_clearance_mm")
            missing_questions.append("請確認零件與掃描障礙物之間須保留的最小安全間隙（mm，例如 3.0）？")
        if is_missing_or_tbd(scan_ref.get("contact_zone_description")):
            missing_fields.append("scan_reference.contact_zone_description")
            missing_questions.append(
                "請指出允許零件貼合掃描檔的安裝面區域（contact_zones 座標與半徑），以免誤判為干涉。"
            )

    return BriefCheckResult(
        passed=(len(missing_fields) == 0),
        missing_fields=missing_fields,
        missing_questions=missing_questions,
        warnings=warnings,
    )


def check_brief_file(path: str | Path) -> BriefCheckResult:
    """Load a brief.yaml file and run clarification checks."""
    brief_path = Path(path)
    with brief_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        return BriefCheckResult(
            passed=False,
            missing_fields=["root"],
            missing_questions=["brief.yaml 必須是有效的 YAML 物件（mapping）。"],
        )
    return check_brief_dict(raw)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cad-check-brief",
        description="Verify that all required design brief dimensions and constraints are clarified before modeling.",
    )
    parser.add_argument("brief", type=Path, help="Path to brief.yaml")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output structured JSON result.",
    )
    args = parser.parse_args(argv)

    try:
        result = check_brief_file(args.brief)
    except Exception as exc:
        print(f"ERROR reading brief {args.brief}: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(result.model_dump(), indent=2, ensure_ascii=False))
    else:
        status = "PASS" if result.passed else "BLOCKED"
        print(f"Brief Clarification Gate: {status}")
        for w in result.warnings:
            print(f"  WARNING: {w}")
        if not result.passed:
            print("Missing fields:", ", ".join(result.missing_fields))
            print("Questions to confirm with user before writing design.py:")
            for idx, q in enumerate(result.missing_questions, start=1):
                print(f"  {idx}. {q}")

    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
