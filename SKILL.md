---
name: headless-cad
description: Spec-driven, clarification-first headless CAD-as-Code engineering skill using build123d (OCCT), 3D scan keep-out checking, ISO 262/273 fastener & DFM gates, preview rendering, and SolidWorks-ready STEP + multi-page 2D drawing generation.
---

# headless-cad Skill (v0.2.2)

Build manufacturable 3D parts and multi-part assemblies (`cnc`, `sheet_metal`, `fdm_3dp`) from natural-language mechanical requirements, outputting clean **B-Rep STEP AP214** (assembly + per-part files for SolidWorks FeatureWorks), **STL**, **2×2 `preview.png`**, and **multi-page 2D engineering drawings** (`.pdf` / `.svg` / `.dxf` / sheet-metal `*_flat.dxf`).

---

## HARD RULE #1: Clarification-First Gate (嚴禁瞎猜尺寸)

**NEVER write `design.py` or guess missing geometry when any critical requirement is ambiguous or `TBD`.**

Before writing any CAD code, confirm ALL 5 mandatory groups with the user, record them in `brief.yaml`, and verify it passes:

```bash
cad-check-brief brief.yaml
```

If `cad-check-brief` exits non-zero, ask the user every question in `missing_questions`:
1. **Part count & roles**: single part vs. symmetric pair (`mount_left`, `mount_right`) vs. multi-part assembly.
2. **Process & material**: `cnc` | `sheet_metal` | `fdm_3dp`, plus exact alloy/polymer (for `sheet_metal`, prefer `Aluminum 5052-H32`, `SUS304`, or `SPCC`; warn against `6061-T6` / `7075`).
3. **Envelope & thickness**: `width_mm`, `depth_mm`, `height_mm`, and `thickness_mm`.
4. **Mounting interfaces**: at least one bolt/bore group with thread/diameter (`M4`, `M6`, `M8`, or functional bore `"22.0 H7"`), kind (`clearance` / `tapped` / `custom`), and hole spacing or coordinates (use paired **One Round + One Slot** via `make_obround_slot` for two-point assemblies; for `fdm_3dp`/`sheet_metal`, clearance holes default to ISO 273 Coarse + up to `+5%` oversize). For PCB/electronics enclosures, also confirm shell wall thickness (`>= 2.0 mm`), lid fastening method (screws vs. snap-fit), and connector/plug cutout clearances.
5. **3D scan / reference model**: whether a `.stl` / `.obj` / `.ply` / `.step` / `.stp` environment or PCB model exists; if yes, its path, `units: mm`, `min_scan_clearance_mm`, and intended `contact_zones`.

---

## Mandatory 4-Stage Workflow

### Stage 1 — Intake (Clarify & Lock Brief)
- Interview the user for any missing items above.
- Write `brief.yaml` and run `cad-check-brief brief.yaml` until it returns `exit code 0`.

### Stage 2 — Inspect (3D Scan / STEP Reference, if applicable)
- Run:
  ```bash
  cad-inspect-scan path/to/scan_or_board.step
  ```
- Read `bbox_min`, `bbox_max`, `extents_mm`, `centroid`, and `is_watertight` from JSON output before designing clearance geometry or defining `ContactZone(...)`.

### Stage 3 — Design & Verify (`design.py` → `cad-run`)
- Write a `design.py` script exporting `build() -> DesignBundle` (see `examples/engine_mount_pair.py`).
- Choose the right mode & fields:
  - `process`: `"cnc"` | `"sheet_metal"` | `"fdm_3dp"`
  - `functional_bores`: e.g. `{"mount_left": ["22.0 H7"]}` to exempt precision bearing/dowel bores from ISO 273 fastener rejection while printing `"Ø22.00 H7 (functional)"` on drawings.
  - `surface_finish`, `edge_break`, `quantity`, `part_thickness`, and (for sheet metal) `sheet_metal: dict[str, SheetMetalInfo]`.
- Run:
  ```bash
  cad-run design.py --out build/
  # Or fast 3D printing iteration skipping 2D PDF/SVG/DXF:
  cad-run design.py --skip-drawing --out build_pcb/
  ```
- Inspect `build/verification_report.json` and remediate any `FAIL` / `WARNING` using the error-code table below until all required gates pass.

### Stage 4 — Review & Handoff (Human-in-the-Loop)
- Present `build/preview.png` (2×2 ortho views with scan overlay & red collision markers if any) plus key bounding dimensions and `verification_report.json` summary to the user.
- Iterate on `design.py` based on user feedback.
- Final handoff deliverables in `build/`:
  - `build/<project>.step` & `build/parts/<part_name>.step` (drag directly into SolidWorks → FeatureWorks to edit features)
  - `build/<project>.pdf` (multi-page: Page 1 Assembly + Pages 2..N Part Detail Sheets with `H1, H2...` crosshairs & Datum coordinates)
  - `build/<project>.svg`, `build/<project>.dxf`, and (for `sheet_metal`) `build/parts/<part_name>_flat.dxf`

---

## CLI Command Cheat Sheet

| Command | Purpose |
| :--- | :--- |
| `cad-doctor` | Check OS, Python, `build123d`, `trimesh`, `matplotlib` & headless self-tests |
| `cad-check-brief brief.yaml [--json]` | Enforce Clarification-First intake gate before modeling |
| `cad-inspect-scan scan.stl` | Dump JSON bounding box, extents, centroid & watertightness |
| `cad-run design.py --out build/ [--strict] [--no-dxf] [--skip-drawing]` | Full v0.2/v0.2.1 build + Gates 1–4 + `preview.png` + STEP/STL + multi-page PDF |
| `cad-build spec.yaml --out build/ [--strict]` | Legacy v0.1 declarative YAML pipeline |

---

## Verification Error Code Remediation Table

| Code / Gate | Meaning | How to Fix in `design.py` |
| :--- | :--- | :--- |
| `ERR_DISCONNECTED_SOLID` (Gate 1) | A named part contains `> 1` floating solid (`loft`/`sweep`/flange failed to fuse) | Check `solid_bboxes` & `min_gap_mm`; use `Rectangle(...).face().moved(...)` for `loft` and overlap sections into flanges (`allow_multi_solid_parts` only if intentional) |
| `NON_STANDARD_BORE` / `NON_STANDARD_SLOT_WIDTH` (Gate 1) | Bore diameter or obround slot width is not within ISO 273 (or `fdm_3dp`/`sheet_metal` Coarse `+5%`) | Use `get_hole_diameter` / `get_process_clearance_diameter` or declare in `functional_bores={"part": ["22.0 H7"]}` |
| `EDGE_MARGIN_TOO_SMALL` (Gate 1) | Hole center to outer part edge `< 1.5 * D` | Increase flange width/margin or move hole inward |
| `TOOL_ACCESS_OBSTRUCTED` (Gate 1) | ISO 4762 screw head + 2 mm wrench cylinder collides with wall/other part | Move hole away from vertical walls/fillets or flip assembly clearance |
| Gate 2 Interference (`vol > 1e-3 mm³`) | Two parts intersect in assembly | Shift `Pos(...)` / `Rot(...)` away from `issue["center"]` |
| `SCAN_COLLISION` (Gate 3) | Part touches or penetrates 3D scan outside `contact_zones` | Re-route `loft` / `sweep` around `collision_center`, or add legitimate mating `ContactZone` |
| `SCAN_CLEARANCE_LOW` (Gate 3) | Minimum distance `< min_scan_clearance_mm` | Increase clearance offset around `closest_point` |
| `CNC_HIGH_MATERIAL_REMOVAL` (Gate 4) | CNC billet volume removed `> 75%` | Evaluate switching `process="sheet_metal"` or two-piece weldment |
| `SHEET_METAL_BRITTLE_MATERIAL` (Gate 4) | `6061` / `7075` selected with `process="sheet_metal"` | Switch to `Aluminum 5052-H32`, `SUS304`, or `SPCC` |
| `SHEET_METAL_THICK_PLATE` (Gate 4) | Sheet metal thickness `>= 6.0 mm` | Evaluate laser-cut + weldment instead of press-brake bending |
| `SHEET_METAL_TIGHT_BEND_RADIUS` (Gate 4) | Inner bend radius `R < 1.0 * t` | Increase bend fillet radius to `>= t` |
| `SHEET_METAL_HOLE_NEAR_BEND` (Gate 4) | Hole edge to bend line `< 2.0 * t + R` | Move hole farther from bend line to avoid stretch distortion |
