"""2D engineering drawing generation (OCCT HLR -> SVG, multi-page PDF, DXF, flat DXF)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import ezdxf
import svgwrite
from build123d import Compound, Edge, GeomType, Part, Solid
from reportlab.lib.units import mm as RL_MM
from reportlab.pdfgen import canvas as rl_canvas

from headless_cad.builder import BuildResult
from headless_cad.schema import CadSpec, HoleSpec
from headless_cad.standards import (
    infer_clearance_thread,
    match_standard_diameter_for_process,
)
from headless_cad.verify import (
    BORE_TOLERANCE_MM,
    DetectedBore,
    DetectedSlot,
    VerificationReport,
    extract_cylindrical_bores,
    extract_obround_slots,
)

if TYPE_CHECKING:
    from headless_cad.design_api import DesignBundle, SheetMetalInfo

A4_WIDTH_MM = 297.0
A4_HEIGHT_MM = 210.0
MARGIN_MM = 10.0
STANDARD_SCALES: tuple[float, ...] = (2.0, 1.0, 0.5, 0.25, 0.2, 0.1)

Point2D = tuple[float, float]
LayerName = Literal["VISIBLE", "HIDDEN", "DIMENSIONS", "CENTERLINE", "BORDER", "TEXT"]


@dataclass
class Polyline2D:
    """2D polyline primitive in sheet coordinates (mm, origin bottom-left)."""

    points: list[Point2D]
    layer: LayerName
    closed: bool = False


@dataclass
class Line2D:
    """2D line segment in sheet coordinates (mm, origin bottom-left)."""

    start: Point2D
    end: Point2D
    layer: LayerName


@dataclass
class Text2D:
    """2D text label in sheet coordinates (mm, origin bottom-left)."""

    position: Point2D
    text: str
    height_mm: float = 3.0
    anchor: Literal["start", "middle", "end"] = "start"
    layer: LayerName = "TEXT"
    rotation_deg: float = 0.0
    bold: bool = False


@dataclass
class ProjectedView:
    """Raw HLR-projected 2D edges for a single orthographic or isometric view."""

    name: str
    visible_polylines: list[list[Point2D]]
    hidden_polylines: list[list[Point2D]]
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    look_at: tuple[float, float, float] = (0.0, 0.0, 0.0)
    x_cam: tuple[float, float, float] = (1.0, 0.0, 0.0)
    y_cam: tuple[float, float, float] = (0.0, 1.0, 0.0)
    z_cam: tuple[float, float, float] = (0.0, 0.0, 1.0)

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.max_y - self.min_y

    def project_point(self, pt: tuple[float, float, float]) -> Point2D:
        rel = (
            pt[0] - self.look_at[0],
            pt[1] - self.look_at[1],
            pt[2] - self.look_at[2],
        )
        u = rel[0] * self.x_cam[0] + rel[1] * self.x_cam[1] + rel[2] * self.x_cam[2]
        v = rel[0] * self.y_cam[0] + rel[1] * self.y_cam[1] + rel[2] * self.y_cam[2]
        return (u, v)


@dataclass
class DrawingSheet:
    """Shared vector intermediate representation for SVG, PDF, and DXF export."""

    width_mm: float = A4_WIDTH_MM
    height_mm: float = A4_HEIGHT_MM
    scale: float = 1.0
    polylines: list[Polyline2D] = field(default_factory=list)
    lines: list[Line2D] = field(default_factory=list)
    texts: list[Text2D] = field(default_factory=list)


def _normalize3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / n, v[1] / n, v[2] / n)


def _cross3(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _discretize_edge(edge: Edge, curve_samples: int = 40) -> list[Point2D] | None:
    if edge.geom_type == GeomType.LINE:
        p0 = edge.position_at(0.0)
        p1 = edge.position_at(1.0)
        dx = float(p1.X) - float(p0.X)
        dy = float(p1.Y) - float(p0.Y)
        if math.hypot(dx, dy) < 1e-5:
            return None
        return [(float(p0.X), float(p0.Y)), (float(p1.X), float(p1.Y))]

    pts: list[Point2D] = []
    for i in range(curve_samples):
        t = i / (curve_samples - 1)
        p = edge.position_at(t)
        pts.append((float(p.X), float(p.Y)))

    total_len = sum(
        math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        for i in range(len(pts) - 1)
    )
    if total_len < 1e-5:
        return None
    return pts


def _project_shape_view(
    shape: Part | Solid | Compound,
    name: str,
    direction: tuple[float, float, float],
    up: tuple[float, float, float],
) -> ProjectedView:
    """Project a shape or assembly orthogonally via OCCT HLR (drawing_view)."""
    center = shape.bounding_box().center()
    look_at = (float(center.X), float(center.Y), float(center.Z))
    viewpoint = (
        look_at[0] + direction[0],
        look_at[1] + direction[1],
        look_at[2] + direction[2],
    )
    hlr = shape.drawing_view(viewpoint, up=up, look_at=center)

    z_cam = _normalize3(direction)
    up_dot = up[0] * z_cam[0] + up[1] * z_cam[1] + up[2] * z_cam[2]
    y_cam = _normalize3(
        (up[0] - up_dot * z_cam[0], up[1] - up_dot * z_cam[1], up[2] - up_dot * z_cam[2])
    )
    x_cam = _normalize3(_cross3(y_cam, z_cam))

    vis_polys: list[list[Point2D]] = []
    hid_polys: list[list[Point2D]] = []
    xs: list[float] = []
    ys: list[float] = []

    for edge in hlr.visible:
        pts = _discretize_edge(edge)
        if pts:
            vis_polys.append(pts)
            for x, y in pts:
                xs.append(x)
                ys.append(y)

    for edge in hlr.hidden:
        pts = _discretize_edge(edge)
        if pts:
            hid_polys.append(pts)
            for x, y in pts:
                xs.append(x)
                ys.append(y)

    if not xs:
        return ProjectedView(
            name, [], [], 0.0, 1.0, 0.0, 1.0, look_at, x_cam, y_cam, z_cam
        )

    return ProjectedView(
        name=name,
        visible_polylines=vis_polys,
        hidden_polylines=hid_polys,
        min_x=min(xs),
        max_x=max(xs),
        min_y=min(ys),
        max_y=max(ys),
        look_at=look_at,
        x_cam=x_cam,
        y_cam=y_cam,
        z_cam=z_cam,
    )


def _select_scale(
    front: ProjectedView,
    top: ProjectedView,
    right: ProjectedView,
    iso: ProjectedView,
) -> float:
    left_avail_w = 168.0 - 44.0
    left_avail_h = 181.0 - 46.0
    iso_avail_w = 94.0
    iso_avail_h = 70.0

    req_w = front.width + right.width
    req_h = front.height + top.height

    for scale in STANDARD_SCALES:
        if (
            req_w * scale <= left_avail_w
            and req_h * scale <= left_avail_h
            and iso.width * scale <= iso_avail_w
            and iso.height * scale <= iso_avail_h
        ):
            return scale

    fit_scale = min(
        left_avail_w / max(req_w, 1e-3),
        left_avail_h / max(req_h, 1e-3),
        iso_avail_w / max(iso.width, 1e-3),
        iso_avail_h / max(iso.height, 1e-3),
    )
    return round(max(fit_scale * 0.9, 0.02), 3)


def _format_scale_label(scale: float) -> str:
    if scale >= 1.0:
        val = int(round(scale)) if abs(scale - round(scale)) < 1e-6 else scale
        return f"{val}:1"
    inv = 1.0 / scale
    val = int(round(inv)) if abs(inv - round(inv)) < 1e-3 else round(inv, 2)
    return f"1:{val}"


def _place_view(
    sheet: DrawingSheet,
    view: ProjectedView,
    origin_x: float,
    origin_y: float,
    scale: float,
    label_y_offset: float = -5.5,
) -> tuple[float, float, float, float]:
    """Place a view so its bottom-left corner lands at (origin_x, origin_y)."""

    def tx(pt: Point2D) -> Point2D:
        return (
            origin_x + (pt[0] - view.min_x) * scale,
            origin_y + (pt[1] - view.min_y) * scale,
        )

    for poly in view.hidden_polylines:
        sheet.polylines.append(
            Polyline2D(points=[tx(p) for p in poly], layer="HIDDEN")
        )
    for poly in view.visible_polylines:
        sheet.polylines.append(
            Polyline2D(points=[tx(p) for p in poly], layer="VISIBLE")
        )

    w = view.width * scale
    h = view.height * scale
    sheet.texts.append(
        Text2D(
            position=(
                origin_x + 0.5 * w,
                origin_y + h + 3.5 if label_y_offset > 0 else origin_y + label_y_offset,
            ),
            text=view.name,
            height_mm=3.2,
            anchor="middle",
            layer="TEXT",
            bold=True,
        )
    )
    return (origin_x, origin_y, origin_x + w, origin_y + h)


def _add_arrowhead(
    sheet: DrawingSheet, tip: Point2D, dir_x: float, dir_y: float, size: float = 2.0
) -> None:
    bx, by = -dir_x, -dir_y
    px, py = -by, bx
    p1 = (tip[0] + bx * size + px * (size * 0.35), tip[1] + by * size + py * (size * 0.35))
    p2 = (tip[0] + bx * size - px * (size * 0.35), tip[1] + by * size - py * (size * 0.35))
    sheet.lines.append(Line2D(tip, p1, "DIMENSIONS"))
    sheet.lines.append(Line2D(tip, p2, "DIMENSIONS"))


def _add_horizontal_dim(
    sheet: DrawingSheet,
    x1: float,
    x2: float,
    y_feature: float,
    y_dim: float,
    value_mm: float,
) -> None:
    sign = 1.0 if y_dim >= y_feature else -1.0
    gap = 1.2 * sign
    overshoot = 1.8 * sign
    sheet.lines.append(Line2D((x1, y_feature + gap), (x1, y_dim + overshoot), "DIMENSIONS"))
    sheet.lines.append(Line2D((x2, y_feature + gap), (x2, y_dim + overshoot), "DIMENSIONS"))
    sheet.lines.append(Line2D((x1, y_dim), (x2, y_dim), "DIMENSIONS"))
    _add_arrowhead(sheet, (x1, y_dim), -1.0, 0.0)
    _add_arrowhead(sheet, (x2, y_dim), 1.0, 0.0)
    sheet.texts.append(
        Text2D(
            position=(0.5 * (x1 + x2), y_dim + 1.4),
            text=f"{value_mm:.1f}",
            height_mm=2.8,
            anchor="middle",
            layer="DIMENSIONS",
        )
    )


def _add_vertical_dim(
    sheet: DrawingSheet,
    y1: float,
    y2: float,
    x_feature: float,
    x_dim: float,
    value_mm: float,
) -> None:
    sign = 1.0 if x_dim >= x_feature else -1.0
    gap = 1.2 * sign
    overshoot = 1.8 * sign
    sheet.lines.append(Line2D((x_feature + gap, y1), (x_dim + overshoot, y1), "DIMENSIONS"))
    sheet.lines.append(Line2D((x_feature + gap, y2), (x_dim + overshoot, y2), "DIMENSIONS"))
    sheet.lines.append(Line2D((x_dim, y1), (x_dim, y2), "DIMENSIONS"))
    _add_arrowhead(sheet, (x_dim, y1), 0.0, -1.0)
    _add_arrowhead(sheet, (x_dim, y2), 0.0, 1.0)
    sheet.texts.append(
        Text2D(
            position=(x_dim - 1.5, 0.5 * (y1 + y2)),
            text=f"{value_mm:.1f}",
            height_mm=2.8,
            anchor="middle",
            layer="DIMENSIONS",
            rotation_deg=90.0,
        )
    )


def _format_hole_callout(part_name: str, hole: HoleSpec) -> str:
    d = hole.resolved_diameter()
    if hole.kind == "tapped" and hole.thread:
        desc = f"{hole.thread} tap (drill Ø{d:.2f})"
    elif hole.kind == "clearance" and hole.thread:
        desc = f"Ø{d:.2f} ({hole.thread} {hole.fit})"
    else:
        tag = "functional" if hole.functional_bore else "custom"
        desc = f"Ø{d:.2f} ({tag})"
    return f"{part_name}.{hole.id} [{hole.face}]: {desc}"


def _describe_bore_for_bundle(
    part_name: str,
    bore: DetectedBore,
    bundle: DesignBundle,
) -> str:
    # 1. Check declared functional bores (e.g. "22.0 H7")
    for fb in bundle.parsed_functional_bores(part_name):
        if abs(fb.diameter - bore.diameter) <= BORE_TOLERANCE_MM:
            return fb.format_callout()

    # 2. Check declared hole annotations
    for h in bundle.hole_annotations.get(part_name, []):
        if abs(h.resolved_diameter() - bore.diameter) <= BORE_TOLERANCE_MM:
            if h.kind == "tapped" and h.thread:
                return f"{h.thread} tap (Ø{bore.diameter:.2f})"
            if h.kind == "clearance" and h.thread:
                return f"Ø{bore.diameter:.2f} ({h.thread} {h.fit})"
            if h.functional_bore:
                return f"Ø{bore.diameter:.2f} (functional)"

    # 3. Infer ISO 273 / process-aware classification from B-Rep diameter
    matches = match_standard_diameter_for_process(
        bore.diameter,
        process=bundle.process,
        tolerance=BORE_TOLERANCE_MM,
        clearance_oversize_pct=bundle.clearance_oversize_pct,
    )
    if matches:
        return f"Ø{bore.diameter:.2f} ({matches[0]})"
    clr = infer_clearance_thread(bore.diameter, tolerance=BORE_TOLERANCE_MM)
    if clr:
        return f"Ø{bore.diameter:.2f} ({clr} clr)"
    return f"Ø{bore.diameter:.2f}"


def _describe_slot_for_bundle(
    slot: DetectedSlot,
    bundle: DesignBundle,
) -> str:
    matches = match_standard_diameter_for_process(
        slot.width,
        process=bundle.process,
        tolerance=BORE_TOLERANCE_MM,
        clearance_oversize_pct=bundle.clearance_oversize_pct,
    )
    tag = ""
    if matches:
        short = (
            matches[0]
            .replace(" clearance (", " ")
            .replace(")", "")
            .replace(" clearance", " clr")
        )
        tag = f" ({short})"
    return f"Slot {slot.width:.1f}x{slot.slot_length:.1f}{tag}"


def _format_datum_coords(
    bore: DetectedBore,
    bb_min: tuple[float, float, float],
) -> str:
    dx = bore.axis_point[0] - bb_min[0]
    dy = bore.axis_point[1] - bb_min[1]
    dz = bore.axis_point[2] - bb_min[2]
    ax, ay, az = abs(bore.axis_dir[0]), abs(bore.axis_dir[1]), abs(bore.axis_dir[2])
    if az >= ax and az >= ay:
        return f"X={dx:.1f}, Y={dy:.1f}"
    if ay >= ax and ay >= az:
        return f"X={dx:.1f}, Z={dz:.1f}"
    return f"Y={dy:.1f}, Z={dz:.1f}"


def _format_slot_datum_coords(
    slot: DetectedSlot,
    bb_min: tuple[float, float, float],
) -> str:
    dx = slot.center[0] - bb_min[0]
    dy = slot.center[1] - bb_min[1]
    dz = slot.center[2] - bb_min[2]
    ax, ay, az = abs(slot.axis_dir[0]), abs(slot.axis_dir[1]), abs(slot.axis_dir[2])
    if az >= ax and az >= ay:
        return f"X={dx:.1f}, Y={dy:.1f}"
    if ay >= ax and ay >= az:
        return f"X={dx:.1f}, Z={dz:.1f}"
    return f"Y={dy:.1f}, Z={dz:.1f}"


def _add_title_block_and_border(
    sheet: DrawingSheet,
    project: str,
    revision: str,
    material: str,
    general_tolerance: str,
    units: str,
    scale: float,
    verification_report: VerificationReport | None,
    sheet_title: str = "ASSEMBLY",
    process: str = "cnc",
    surface_finish: str = "As Machined",
    edge_break: str = "Break all sharp edges C0.5 / Deburr",
    quantity: int = 1,
    thickness_note: str | None = None,
) -> tuple[float, float, float, float]:
    """Draw A4 border and enhanced v0.2.1 title block; returns title-block bbox."""
    m = MARGIN_MM
    w = sheet.width_mm
    h = sheet.height_mm

    sheet.polylines.append(
        Polyline2D(
            points=[(m, m), (w - m, m), (w - m, h - m), (m, h - m)],
            layer="BORDER",
            closed=True,
        )
    )

    # Title block in bottom-right: x in [187, 287], y in [10, 54] (height 44 mm)
    tb_x0, tb_y0 = w - m - 100.0, m
    tb_x1, tb_y1 = w - m, m + 44.0
    sheet.polylines.append(
        Polyline2D(
            points=[(tb_x0, tb_y0), (tb_x1, tb_y0), (tb_x1, tb_y1), (tb_x0, tb_y1)],
            layer="BORDER",
            closed=True,
        )
    )
    for y_div in (tb_y0 + 8.5, tb_y0 + 17.0, tb_y0 + 25.5, tb_y0 + 34.5):
        sheet.lines.append(Line2D((tb_x0, y_div), (tb_x1, y_div), "BORDER"))
    sheet.lines.append(Line2D((tb_x0 + 54.0, tb_y0), (tb_x0 + 54.0, tb_y0 + 34.5), "BORDER"))

    status_text = (
        "PASS"
        if verification_report and verification_report.passed
        else ("FAIL" if verification_report else "UNVERIFIED")
    )

    sheet.texts.extend(
        [
            Text2D(
                (tb_x0 + 2.5, tb_y0 + 37.5),
                f"{project} [{sheet_title}]",
                3.0,
                layer="TEXT",
                bold=True,
            ),
            Text2D(
                (tb_x1 - 2.5, tb_y0 + 37.5),
                f"REV {revision}",
                2.6,
                anchor="end",
                layer="TEXT",
            ),
            Text2D((tb_x0 + 2.5, tb_y0 + 28.5), f"MAT: {material}", 2.3, layer="TEXT"),
            Text2D((tb_x0 + 56.0, tb_y0 + 28.5), f"TOL: {general_tolerance}", 2.3, layer="TEXT"),
            Text2D(
                (tb_x0 + 2.5, tb_y0 + 20.0),
                f"FINISH: {surface_finish}",
                2.2,
                layer="TEXT",
            ),
            Text2D(
                (tb_x0 + 56.0, tb_y0 + 20.0),
                f"PROC: {process.upper()} | QTY: {quantity}",
                2.2,
                layer="TEXT",
            ),
            Text2D(
                (tb_x0 + 2.5, tb_y0 + 11.5),
                f"SCALE: {_format_scale_label(scale)} ({units})",
                2.3,
                layer="TEXT",
            ),
            Text2D(
                (tb_x0 + 56.0, tb_y0 + 11.5),
                thickness_note if thickness_note else "PROJ: 3RD ANGLE",
                2.3,
                layer="TEXT",
            ),
            Text2D((tb_x0 + 2.5, tb_y0 + 3.0), edge_break[:32], 2.0, layer="TEXT"),
            Text2D(
                (tb_x0 + 56.0, tb_y0 + 3.0),
                f"QA GATES: {status_text}",
                2.4,
                layer="TEXT",
                bold=True,
            ),
        ]
    )
    return (tb_x0, tb_y0, tb_x1, tb_y1)


def _add_schedule_box(
    sheet: DrawingSheet,
    tb_x0: float,
    tb_x1: float,
    tb_y1: float,
    title: str,
    lines: list[str],
    box_height: float = 54.0,
) -> None:
    hs_x0, hs_y0 = tb_x0, tb_y1 + 4.0
    hs_x1, hs_y1 = tb_x1, tb_y1 + 4.0 + box_height
    sheet.polylines.append(
        Polyline2D(
            points=[(hs_x0, hs_y0), (hs_x1, hs_y0), (hs_x1, hs_y1), (hs_x0, hs_y1)],
            layer="BORDER",
            closed=True,
        )
    )
    sheet.lines.append(Line2D((hs_x0, hs_y1 - 6.5), (hs_x1, hs_y1 - 6.5), "BORDER"))
    sheet.texts.append(
        Text2D((hs_x0 + 2.5, hs_y1 - 4.5), title, 2.5, layer="TEXT", bold=True)
    )
    y_cursor = hs_y1 - 10.5
    max_lines = int((box_height - 10.0) / 4.6)
    for line in lines[:max_lines]:
        sheet.texts.append(Text2D((hs_x0 + 2.5, y_cursor), line[:54], 2.1, layer="TEXT"))
        y_cursor -= 4.6
    if len(lines) > max_lines:
        sheet.texts.append(
            Text2D(
                (hs_x0 + 2.5, y_cursor),
                f"... +{len(lines) - max_lines} more entries",
                2.0,
                layer="TEXT",
            )
        )


def build_drawing_sheet(
    build_result: BuildResult,
    verification_report: VerificationReport | None = None,
) -> DrawingSheet:
    """Create v0.1-compatible 4-view assembly A4 landscape drawing IR."""
    spec = build_result.spec
    asm = build_result.assembly
    front = _project_shape_view(asm, "FRONT", (0.0, -1000.0, 0.0), (0.0, 0.0, 1.0))
    top = _project_shape_view(asm, "TOP", (0.0, 0.0, 1000.0), (0.0, 1.0, 0.0))
    right = _project_shape_view(asm, "RIGHT", (1000.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    iso = _project_shape_view(asm, "ISOMETRIC", (1000.0, -1000.0, 1000.0), (0.0, 0.0, 1.0))

    scale = _select_scale(front, top, right, iso)
    sheet = DrawingSheet(scale=scale)

    front_x, front_y = 30.0, 28.0
    gap_x, gap_y = 24.0, 24.0
    fx0, fy0, fx1, fy1 = _place_view(sheet, front, front_x, front_y, scale)
    tx0, ty0, _, _ = _place_view(
        sheet, top, front_x, fy1 + gap_y, scale, label_y_offset=3.5
    )
    rx0, ry0, rx1, _ = _place_view(sheet, right, fx1 + gap_x, front_y, scale)

    iso_w, iso_h = iso.width * scale, iso.height * scale
    iso_x = 187.0 + max(0.0, 0.5 * (100.0 - iso_w))
    iso_y = 114.0 + max(0.0, 0.5 * (76.0 - iso_h))
    _place_view(sheet, iso, iso_x, iso_y, scale, label_y_offset=3.5)

    _add_horizontal_dim(sheet, fx0, fx1, fy0, fy0 - 11.0, front.width)
    _add_vertical_dim(sheet, fy0, fy1, fx0, fx0 - 10.0, front.height)
    _add_vertical_dim(sheet, ty0, ty0 + top.height * scale, tx0, tx0 - 10.0, top.height)
    _add_horizontal_dim(sheet, rx0, rx1, ry0, ry0 - 11.0, right.width)

    tb_x0, _, tb_x1, tb_y1 = _add_title_block_and_border(
        sheet,
        project=spec.project,
        revision=spec.revision,
        material=spec.material,
        general_tolerance=spec.general_tolerance,
        units=spec.units,
        scale=scale,
        verification_report=verification_report,
        sheet_title="ASSEMBLY",
        process=spec.process,
        surface_finish=spec.surface_finish,
        edge_break=spec.edge_break,
        quantity=spec.quantity,
    )

    callouts = [
        _format_hole_callout(part.name, hole)
        for part in spec.parts
        for hole in part.holes
    ]
    _add_schedule_box(sheet, tb_x0, tb_x1, tb_y1, "HOLE & THREAD SCHEDULE", callouts)
    return sheet


def build_assembly_sheet(
    bundle: DesignBundle,
    verification_report: VerificationReport | None = None,
) -> DrawingSheet:
    """Create Page 1 (Assembly Overview + Sub-Part Datum Offsets) for a DesignBundle."""
    asm = bundle.to_compound()
    asm_bb = asm.bounding_box()
    front = _project_shape_view(asm, "FRONT", (0.0, -1000.0, 0.0), (0.0, 0.0, 1.0))
    top = _project_shape_view(asm, "TOP", (0.0, 0.0, 1000.0), (0.0, 1.0, 0.0))
    right = _project_shape_view(asm, "RIGHT", (1000.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    iso = _project_shape_view(asm, "ISOMETRIC", (1000.0, -1000.0, 1000.0), (0.0, 0.0, 1.0))

    scale = _select_scale(front, top, right, iso)
    sheet = DrawingSheet(scale=scale)

    front_x, front_y = 30.0, 28.0
    gap_x, gap_y = 24.0, 24.0
    fx0, fy0, fx1, fy1 = _place_view(sheet, front, front_x, front_y, scale)
    tx0, ty0, _, _ = _place_view(
        sheet, top, front_x, fy1 + gap_y, scale, label_y_offset=3.5
    )
    rx0, ry0, rx1, _ = _place_view(sheet, right, fx1 + gap_x, front_y, scale)

    iso_w, iso_h = iso.width * scale, iso.height * scale
    iso_x = 187.0 + max(0.0, 0.5 * (100.0 - iso_w))
    iso_y = 114.0 + max(0.0, 0.5 * (76.0 - iso_h))
    _place_view(sheet, iso, iso_x, iso_y, scale, label_y_offset=3.5)

    _add_horizontal_dim(sheet, fx0, fx1, fy0, fy0 - 11.0, front.width)
    _add_vertical_dim(sheet, fy0, fy1, fx0, fx0 - 10.0, front.height)
    _add_vertical_dim(sheet, ty0, ty0 + top.height * scale, tx0, tx0 - 10.0, top.height)
    _add_horizontal_dim(sheet, rx0, rx1, ry0, ry0 - 11.0, right.width)

    tb_x0, _, tb_x1, tb_y1 = _add_title_block_and_border(
        sheet,
        project=bundle.project,
        revision=bundle.revision,
        material=bundle.material,
        general_tolerance=bundle.general_tolerance,
        units=bundle.units,
        scale=scale,
        verification_report=verification_report,
        sheet_title=f"ASSEMBLY (1/{1 + len(bundle.parts)})",
        process=bundle.process,
        surface_finish=bundle.surface_finish,
        edge_break=bundle.edge_break,
        quantity=bundle.quantity,
    )

    # Sub-part bounding boxes + relative datum offsets (v0.2.1 Section 5.2 item 19)
    schedule_lines: list[str] = []
    for p_name, p_solid in bundle.parts.items():
        pbb = p_solid.bounding_box()
        dx = float(pbb.min.X) - float(asm_bb.min.X)
        dy = float(pbb.min.Y) - float(asm_bb.min.Y)
        dz = float(pbb.min.Z) - float(asm_bb.min.Z)
        schedule_lines.append(
            f"{p_name}: {pbb.size.X:.1f}x{pbb.size.Y:.1f}x{pbb.size.Z:.1f} "
            f"@({dx:.1f},{dy:.1f},{dz:.1f})"
        )
        t_val = bundle.part_thickness.get(p_name)
        if t_val is not None:
            schedule_lines[-1] += f" t={t_val:.1f}"

    if bundle.hole_annotations:
        for p_name, holes in bundle.hole_annotations.items():
            for h in holes:
                schedule_lines.append(_format_hole_callout(p_name, h))
    else:
        for p_name, p_solid in bundle.parts.items():
            bores = extract_cylindrical_bores(p_solid, part_name=p_name)
            for idx, bore in enumerate(bores, start=1):
                desc = _describe_bore_for_bundle(p_name, bore, bundle)
                schedule_lines.append(f"{p_name}.H{idx}: {desc}")
            slots = extract_obround_slots(p_solid, part_name=p_name)
            for idx, slot in enumerate(slots, start=1):
                desc = _describe_slot_for_bundle(slot, bundle)
                schedule_lines.append(f"{p_name}.S{idx}: {desc}")

    _add_schedule_box(
        sheet,
        tb_x0,
        tb_x1,
        tb_y1,
        "SUB-PART DATUMS & FEATURE SCHEDULE",
        schedule_lines,
    )
    return sheet


def _draw_bore_crosshairs(
    sheet: DrawingSheet,
    view: ProjectedView,
    origin_x: float,
    origin_y: float,
    scale: float,
    labeled_bores: list[tuple[str, DetectedBore]],
) -> None:
    """Draw center crosshairs and H1/H2 labels on views perpendicular to a bore axis."""
    for label, bore in labeled_bores:
        dot_z = abs(
            bore.axis_dir[0] * view.z_cam[0]
            + bore.axis_dir[1] * view.z_cam[1]
            + bore.axis_dir[2] * view.z_cam[2]
        )
        if dot_z < 0.985:
            continue
        u, v = view.project_point(bore.axis_point)
        cx = origin_x + (u - view.min_x) * scale
        cy = origin_y + (v - view.min_y) * scale
        arm = max(2.2, (0.5 * bore.diameter + 1.5) * scale)
        sheet.lines.append(Line2D((cx - arm, cy), (cx + arm, cy), "CENTERLINE"))
        sheet.lines.append(Line2D((cx, cy - arm), (cx, cy + arm), "CENTERLINE"))
        sheet.texts.append(
            Text2D(
                position=(cx + arm + 0.8, cy + 1.0),
                text=label,
                height_mm=2.4,
                layer="DIMENSIONS",
                bold=True,
            )
        )


def _draw_slot_crosshairs(
    sheet: DrawingSheet,
    view: ProjectedView,
    origin_x: float,
    origin_y: float,
    scale: float,
    labeled_slots: list[tuple[str, DetectedSlot]],
) -> None:
    """Draw center crosshairs and S1/S2 labels on views perpendicular to an obround slot axis."""
    for label, slot in labeled_slots:
        dot_z = abs(
            slot.axis_dir[0] * view.z_cam[0]
            + slot.axis_dir[1] * view.z_cam[1]
            + slot.axis_dir[2] * view.z_cam[2]
        )
        if dot_z < 0.985:
            continue
        u, v = view.project_point(slot.center)
        cx = origin_x + (u - view.min_x) * scale
        cy = origin_y + (v - view.min_y) * scale
        arm = max(2.2, (0.5 * slot.slot_length + 1.5) * scale)
        sheet.lines.append(Line2D((cx - arm, cy), (cx + arm, cy), "CENTERLINE"))
        sheet.lines.append(Line2D((cx, cy - arm), (cx, cy + arm), "CENTERLINE"))
        sheet.texts.append(
            Text2D(
                position=(cx + arm + 0.8, cy + 1.0),
                text=label,
                height_mm=2.4,
                layer="DIMENSIONS",
                bold=True,
            )
        )


def build_part_detail_sheet(
    part_name: str,
    part_solid: Part | Solid,
    bundle: DesignBundle,
    verification_report: VerificationReport | None = None,
) -> DrawingSheet:
    """Create a machinable Part Detail Sheet (v0.2.1 Section 5.2)."""
    front = _project_shape_view(part_solid, "FRONT", (0.0, -1000.0, 0.0), (0.0, 0.0, 1.0))
    top = _project_shape_view(part_solid, "TOP", (0.0, 0.0, 1000.0), (0.0, 1.0, 0.0))
    right = _project_shape_view(part_solid, "RIGHT", (1000.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    iso = _project_shape_view(
        part_solid, "ISOMETRIC", (1000.0, -1000.0, 1000.0), (0.0, 0.0, 1.0)
    )

    scale = _select_scale(front, top, right, iso)
    sheet = DrawingSheet(scale=scale)

    front_x, front_y = 30.0, 28.0
    gap_x, gap_y = 24.0, 24.0
    fx0, fy0, fx1, fy1 = _place_view(sheet, front, front_x, front_y, scale)
    tx0, ty0, _, _ = _place_view(
        sheet, top, front_x, fy1 + gap_y, scale, label_y_offset=3.5
    )
    rx0, ry0, rx1, _ = _place_view(sheet, right, fx1 + gap_x, front_y, scale)

    iso_w, iso_h = iso.width * scale, iso.height * scale
    iso_x = 187.0 + max(0.0, 0.5 * (100.0 - iso_w))
    iso_y = 114.0 + max(0.0, 0.5 * (76.0 - iso_h))
    _place_view(sheet, iso, iso_x, iso_y, scale, label_y_offset=3.5)

    _add_horizontal_dim(sheet, fx0, fx1, fy0, fy0 - 11.0, front.width)
    _add_vertical_dim(sheet, fy0, fy1, fx0, fx0 - 10.0, front.height)
    _add_vertical_dim(sheet, ty0, ty0 + top.height * scale, tx0, tx0 - 10.0, top.height)
    _add_horizontal_dim(sheet, rx0, rx1, ry0, ry0 - 11.0, right.width)

    # Extract and sort B-Rep bores & obround slots deterministically for H1/S1 crosshairs + datum coords
    raw_bores = extract_cylindrical_bores(part_solid, part_name=part_name)
    raw_bores.sort(key=lambda b: (b.axis_point[0], b.axis_point[1], b.axis_point[2]))
    labeled_bores = [(f"H{idx}", bore) for idx, bore in enumerate(raw_bores, start=1)]

    raw_slots = extract_obround_slots(part_solid, part_name=part_name)
    raw_slots.sort(key=lambda s: (s.center[0], s.center[1], s.center[2]))
    labeled_slots = [(f"S{idx}", slot) for idx, slot in enumerate(raw_slots, start=1)]

    _draw_bore_crosshairs(sheet, front, fx0, fy0, scale, labeled_bores)
    _draw_bore_crosshairs(sheet, top, tx0, ty0, scale, labeled_bores)
    _draw_bore_crosshairs(sheet, right, rx0, ry0, scale, labeled_bores)
    _draw_slot_crosshairs(sheet, front, fx0, fy0, scale, labeled_slots)
    _draw_slot_crosshairs(sheet, top, tx0, ty0, scale, labeled_slots)
    _draw_slot_crosshairs(sheet, right, rx0, ry0, scale, labeled_slots)

    # Thickness note (Section 5.2 item 18)
    sm_info = bundle.sheet_metal.get(part_name)
    thickness_val = (
        sm_info.thickness
        if sm_info is not None
        else bundle.part_thickness.get(part_name)
    )
    t_note = f"THICK: t={thickness_val:.1f}mm" if thickness_val is not None else None
    if thickness_val is not None:
        sheet.texts.append(
            Text2D(
                position=(14.0, 194.0),
                text=f"PART: {part_name} | NOMINAL THICKNESS t = {thickness_val:.1f} mm",
                height_mm=2.8,
                layer="DIMENSIONS",
                bold=True,
            )
        )
    else:
        sheet.texts.append(
            Text2D(
                position=(14.0, 194.0),
                text=f"PART DETAIL: {part_name}",
                height_mm=2.8,
                layer="DIMENSIONS",
                bold=True,
            )
        )

    tb_x0, _, tb_x1, tb_y1 = _add_title_block_and_border(
        sheet,
        project=bundle.project,
        revision=bundle.revision,
        material=bundle.material,
        general_tolerance=bundle.general_tolerance,
        units=bundle.units,
        scale=scale,
        verification_report=verification_report,
        sheet_title=f"PART: {part_name}",
        process=bundle.process,
        surface_finish=bundle.surface_finish,
        edge_break=bundle.edge_break,
        quantity=bundle.quantity,
        thickness_note=t_note,
    )

    pbb = part_solid.bounding_box()
    bb_min = (float(pbb.min.X), float(pbb.min.Y), float(pbb.min.Z))
    hole_lines: list[str] = []
    for label, bore in labeled_bores:
        desc = _describe_bore_for_bundle(part_name, bore, bundle)
        datum_str = _format_datum_coords(bore, bb_min)
        hole_lines.append(f"{label}: {desc} @ {datum_str}")
    for label, slot in labeled_slots:
        desc = _describe_slot_for_bundle(slot, bundle)
        datum_str = _format_slot_datum_coords(slot, bb_min)
        hole_lines.append(f"{label}: {desc} @ {datum_str}")
    if not hole_lines:
        hole_lines.append("No cylindrical holes on this part.")

    _add_schedule_box(
        sheet,
        tb_x0,
        tb_x1,
        tb_y1,
        "HOLE & DATUM COORDINATE SCHEDULE",
        hole_lines,
    )
    return sheet


def export_svg(sheet: DrawingSheet, path: str | Path) -> Path:
    """Render DrawingSheet to a vector SVG file (units: mm)."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = sheet.width_mm, sheet.height_mm

    dwg = svgwrite.Drawing(
        filename=str(out_path),
        size=(f"{w}mm", f"{h}mm"),
        viewBox=f"0 0 {w} {h}",
    )
    dwg.defs.add(
        dwg.style(
            "text { font-family: Helvetica, Arial, sans-serif; fill: #111111; }"
        )
    )
    dwg.add(dwg.rect(insert=(0, 0), size=(w, h), fill="#ffffff"))

    layer_styles: dict[LayerName, dict[str, str | float]] = {
        "VISIBLE": {"stroke": "#111111", "stroke_width": 0.35, "fill": "none"},
        "HIDDEN": {
            "stroke": "#666666",
            "stroke_width": 0.20,
            "stroke_dasharray": "1.5,1.0",
            "fill": "none",
        },
        "DIMENSIONS": {"stroke": "#0055aa", "stroke_width": 0.20, "fill": "none"},
        "CENTERLINE": {
            "stroke": "#cc2222",
            "stroke_width": 0.18,
            "stroke_dasharray": "2.0,0.8,0.5,0.8",
            "fill": "none",
        },
        "BORDER": {"stroke": "#111111", "stroke_width": 0.45, "fill": "none"},
        "TEXT": {"stroke": "none", "fill": "#111111"},
    }

    def svg_pt(pt: Point2D) -> tuple[float, float]:
        return (round(pt[0], 4), round(h - pt[1], 4))

    for poly in sheet.polylines:
        style = layer_styles[poly.layer]
        pts = [svg_pt(p) for p in poly.points]
        if poly.closed:
            dwg.add(dwg.polygon(points=pts, **style))
        else:
            dwg.add(dwg.polyline(points=pts, **style))

    for line in sheet.lines:
        style = layer_styles[line.layer]
        dwg.add(dwg.line(start=svg_pt(line.start), end=svg_pt(line.end), **style))

    for txt in sheet.texts:
        sx, sy = svg_pt(txt.position)
        fill = "#0055aa" if txt.layer == "DIMENSIONS" else "#111111"
        attrs: dict[str, str] = {
            "font-size": f"{txt.height_mm}px",
            "text-anchor": txt.anchor,
            "fill": fill,
            "font-weight": "bold" if txt.bold else "normal",
        }
        if abs(txt.rotation_deg) > 1e-3:
            attrs["transform"] = f"rotate({-txt.rotation_deg} {sx} {sy})"
        dwg.add(dwg.text(txt.text, insert=(sx, sy), **attrs))

    dwg.save(pretty=True)
    return out_path


def _draw_sheet_on_pdf_canvas(c: rl_canvas.Canvas, sheet: DrawingSheet) -> None:
    def set_layer_style(layer: LayerName) -> None:
        if layer == "VISIBLE":
            c.setStrokeColorRGB(0.07, 0.07, 0.07)
            c.setLineWidth(0.35 * RL_MM)
            c.setDash()
        elif layer == "HIDDEN":
            c.setStrokeColorRGB(0.42, 0.42, 0.42)
            c.setLineWidth(0.20 * RL_MM)
            c.setDash([1.5 * RL_MM, 1.0 * RL_MM])
        elif layer == "DIMENSIONS":
            c.setStrokeColorRGB(0.0, 0.33, 0.67)
            c.setLineWidth(0.20 * RL_MM)
            c.setDash()
        elif layer == "CENTERLINE":
            c.setStrokeColorRGB(0.80, 0.13, 0.13)
            c.setLineWidth(0.18 * RL_MM)
            c.setDash([2.0 * RL_MM, 0.8 * RL_MM, 0.5 * RL_MM, 0.8 * RL_MM])
        elif layer == "BORDER":
            c.setStrokeColorRGB(0.07, 0.07, 0.07)
            c.setLineWidth(0.45 * RL_MM)
            c.setDash()

    for poly in sheet.polylines:
        if len(poly.points) < 2:
            continue
        set_layer_style(poly.layer)
        p = c.beginPath()
        p.moveTo(poly.points[0][0] * RL_MM, poly.points[0][1] * RL_MM)
        for x, y in poly.points[1:]:
            p.lineTo(x * RL_MM, y * RL_MM)
        if poly.closed:
            p.close()
        c.drawPath(p, stroke=1, fill=0)

    for line in sheet.lines:
        set_layer_style(line.layer)
        c.line(
            line.start[0] * RL_MM,
            line.start[1] * RL_MM,
            line.end[0] * RL_MM,
            line.end[1] * RL_MM,
        )

    c.setDash()
    for txt in sheet.texts:
        font_name = "Helvetica-Bold" if txt.bold else "Helvetica"
        font_size = txt.height_mm * RL_MM
        c.setFont(font_name, font_size)
        if txt.layer == "DIMENSIONS":
            c.setFillColorRGB(0.0, 0.33, 0.67)
        else:
            c.setFillColorRGB(0.07, 0.07, 0.07)

        c.saveState()
        c.translate(txt.position[0] * RL_MM, txt.position[1] * RL_MM)
        if abs(txt.rotation_deg) > 1e-3:
            c.rotate(txt.rotation_deg)
        if txt.anchor == "middle":
            c.drawCentredString(0.0, 0.0, txt.text)
        elif txt.anchor == "end":
            c.drawRightString(0.0, 0.0, txt.text)
        else:
            c.drawString(0.0, 0.0, txt.text)
        c.restoreState()


def export_pdf(sheet: DrawingSheet, path: str | Path) -> Path:
    """Render a single DrawingSheet to an A4 landscape vector PDF."""
    return export_multipage_pdf([sheet], path)


def export_multipage_pdf(sheets: list[DrawingSheet], path: str | Path) -> Path:
    """Render multiple DrawingSheets (Assembly + Part Details) into a multi-page PDF."""
    if not sheets:
        raise ValueError("export_multipage_pdf requires at least one DrawingSheet")
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first = sheets[0]
    c = rl_canvas.Canvas(
        str(out_path),
        pagesize=(first.width_mm * RL_MM, first.height_mm * RL_MM),
    )
    for sheet in sheets:
        c.setPageSize((sheet.width_mm * RL_MM, sheet.height_mm * RL_MM))
        _draw_sheet_on_pdf_canvas(c, sheet)
        c.showPage()
    c.save()
    return out_path


def export_dxf(sheet: DrawingSheet, path: str | Path) -> Path:
    """Render DrawingSheet to a layered R2010 DXF file via ezdxf."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # millimetres

    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[0.6, 0.4, -0.2])
    if "CENTER" not in doc.linetypes:
        doc.linetypes.add("CENTER", pattern=[1.25, 0.75, -0.25, 0.25, -0.25])

    doc.layers.add("VISIBLE", color=7)
    doc.layers.add("HIDDEN", color=8, linetype="DASHED")
    doc.layers.add("DIMENSIONS", color=5)
    doc.layers.add("CENTERLINE", color=1, linetype="CENTER")
    doc.layers.add("BORDER", color=7)
    doc.layers.add("TEXT", color=7)

    msp = doc.modelspace()

    for poly in sheet.polylines:
        if len(poly.points) < 2:
            continue
        msp.add_lwpolyline(
            poly.points,
            close=poly.closed,
            dxfattribs={"layer": poly.layer},
        )

    for line in sheet.lines:
        msp.add_line(line.start, line.end, dxfattribs={"layer": line.layer})

    for txt in sheet.texts:
        dxf_entity = msp.add_text(
            txt.text,
            height=txt.height_mm,
            dxfattribs={
                "layer": txt.layer,
                "rotation": txt.rotation_deg,
            },
        )
        dxf_entity.set_placement(txt.position)

    doc.saveas(str(out_path))
    return out_path


def export_sheet_metal_flat_dxf(
    part_name: str,
    sm_info: SheetMetalInfo,
    path: str | Path,
) -> Path:
    """Export a 1:1 sheet-metal flat-pattern DXF with cut outline and bend lines."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[0.6, 0.4, -0.2])

    doc.layers.add("CUT_OUTLINE", color=7)
    doc.layers.add("BEND_LINE", color=1, linetype="DASHED")
    doc.layers.add("TEXT", color=3)
    msp = doc.modelspace()

    t = sm_info.thickness
    width = sm_info.width or 50.0

    if sm_info.flat_outline and len(sm_info.flat_outline) >= 3:
        msp.add_lwpolyline(
            sm_info.flat_outline, close=True, dxfattribs={"layer": "CUT_OUTLINE"}
        )
        for idx, bend in enumerate(sm_info.bends, start=1):
            if bend.bend_line_start and bend.bend_line_end:
                msp.add_line(
                    bend.bend_line_start,
                    bend.bend_line_end,
                    dxfattribs={"layer": "BEND_LINE"},
                )
                mid_x = 0.5 * (bend.bend_line_start[0] + bend.bend_line_end[0])
                mid_y = 0.5 * (bend.bend_line_start[1] + bend.bend_line_end[1])
                ba = math.radians(abs(bend.angle_deg)) * (
                    bend.inner_radius + bend.k_factor * t
                )
                msp.add_text(
                    f"BEND {idx}: {bend.angle_deg:.1f} deg R{bend.inner_radius:.1f} "
                    f"(K={bend.k_factor:.2f}, BA={ba:.2f})",
                    height=2.5,
                    dxfattribs={"layer": "TEXT"},
                ).set_placement((mid_x, mid_y + 1.5))
    else:
        # Compute 1:1 flat length from flange lengths + bend allowance BA = theta*(R + K*t)
        total_len = 0.0
        bend_positions: list[tuple[float, float, float, float, float]] = []
        if sm_info.bends:
            for idx, bend in enumerate(sm_info.bends):
                ba = math.radians(abs(bend.angle_deg)) * (
                    bend.inner_radius + bend.k_factor * t
                )
                if bend.flange_lengths:
                    leg1, leg2 = bend.flange_lengths
                    if idx == 0:
                        total_len += leg1
                    bend_positions.append(
                        (
                            total_len + 0.5 * ba,
                            bend.angle_deg,
                            bend.inner_radius,
                            bend.k_factor,
                            ba,
                        )
                    )
                    total_len += ba + leg2
                else:
                    bend_positions.append(
                        (
                            total_len + 20.0 + 0.5 * ba,
                            bend.angle_deg,
                            bend.inner_radius,
                            bend.k_factor,
                            ba,
                        )
                    )
                    total_len += 40.0 + ba
        else:
            total_len = 60.0

        outline = [(0.0, 0.0), (width, 0.0), (width, total_len), (0.0, total_len)]
        msp.add_lwpolyline(outline, close=True, dxfattribs={"layer": "CUT_OUTLINE"})
        for idx, (y_bend, angle_deg, r_in, k_fac, ba) in enumerate(
            bend_positions, start=1
        ):
            msp.add_line(
                (0.0, y_bend), (width, y_bend), dxfattribs={"layer": "BEND_LINE"}
            )
            msp.add_text(
                f"BEND {idx}: {angle_deg:.1f} deg R{r_in:.1f} (K={k_fac:.2f}, BA={ba:.2f})",
                height=2.5,
                dxfattribs={"layer": "TEXT"},
            ).set_placement((2.0, y_bend + 1.5))

    # Export 1:1 laser-cut holes & obround slots on CUT_OUTLINE
    for hole in sm_info.flat_circles:
        msp.add_circle(
            hole.center,
            radius=0.5 * hole.diameter,
            dxfattribs={"layer": "CUT_OUTLINE"},
        )
    for slot in sm_info.flat_slots:
        cx, cy = slot.center
        r = 0.5 * slot.width
        he = 0.5 * slot.elongation
        rad = math.radians(slot.angle_deg)
        ca, sa = math.cos(rad), math.sin(rad)

        def _rot_pt(lx: float, ly: float) -> tuple[float, float]:
            return (cx + lx * ca - ly * sa, cy + lx * sa + ly * ca)

        p1 = _rot_pt(-he, -r)
        p2 = _rot_pt(he, -r)
        p3 = _rot_pt(he, r)
        p4 = _rot_pt(-he, r)
        # Bulge=1.0 produces exact 180-degree CCW semicircular arcs at both slot ends
        msp.add_lwpolyline(
            [
                (p1[0], p1[1], 0.0, 0.0, 0.0),
                (p2[0], p2[1], 0.0, 0.0, 1.0),
                (p3[0], p3[1], 0.0, 0.0, 0.0),
                (p4[0], p4[1], 0.0, 0.0, 1.0),
            ],
            format="xyseb",
            close=True,
            dxfattribs={"layer": "CUT_OUTLINE"},
        )

    msp.add_text(
        f"FLAT PATTERN 1:1 - {part_name} (t={t:.2f} mm)",
        height=3.0,
        dxfattribs={"layer": "TEXT"},
    ).set_placement((0.0, -6.0))

    doc.saveas(str(out_path))
    return out_path


def generate_drawings(
    build_result: BuildResult,
    out_dir: str | Path,
    verification_report: VerificationReport | None = None,
    export_dxf_flag: bool = True,
) -> dict[str, Path]:
    """Build v0.1 2D drawing IR and export SVG, PDF, and optionally DXF."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    project = build_result.spec.project
    sheet = build_drawing_sheet(build_result, verification_report=verification_report)

    outputs: dict[str, Path] = {
        "svg": export_svg(sheet, out / f"{project}.svg"),
        "pdf": export_pdf(sheet, out / f"{project}.pdf"),
    }
    if export_dxf_flag:
        outputs["dxf"] = export_dxf(sheet, out / f"{project}.dxf")
    return outputs


def generate_bundle_drawings(
    bundle: DesignBundle,
    out_dir: str | Path,
    verification_report: VerificationReport | None = None,
    export_dxf_flag: bool = True,
) -> dict[str, Any]:
    """Generate multi-page PDF (Assembly + Part Details), SVG, DXF, and optional flat DXFs."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    parts_dir = out / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    asm_sheet = build_assembly_sheet(bundle, verification_report=verification_report)
    part_sheets = [
        build_part_detail_sheet(
            p_name, p_solid, bundle, verification_report=verification_report
        )
        for p_name, p_solid in bundle.parts.items()
    ]

    pdf_path = export_multipage_pdf([asm_sheet, *part_sheets], out / f"{bundle.project}.pdf")
    svg_path = export_svg(asm_sheet, out / f"{bundle.project}.svg")

    outputs: dict[str, Any] = {
        "pdf": pdf_path,
        "svg": svg_path,
        "page_count": 1 + len(part_sheets),
        "flat_dxfs": {},
    }
    if export_dxf_flag:
        outputs["dxf"] = export_dxf(asm_sheet, out / f"{bundle.project}.dxf")

    if bundle.process == "sheet_metal":
        for p_name, sm_info in bundle.sheet_metal.items():
            safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", p_name)
            flat_path = export_sheet_metal_flat_dxf(
                p_name, sm_info, parts_dir / f"{safe_name}_flat.dxf"
            )
            outputs["flat_dxfs"][p_name] = flat_path

    return outputs
