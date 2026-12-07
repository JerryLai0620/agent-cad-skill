"""Automated verification gates: ISO standards/mechanical, OCCT interference, scan, and DFM."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from build123d import Align, Compound, Cylinder, GeomType, Part, Pos, Rot, Solid
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_OUT

from headless_cad.builder import BuildResult, PlacedPart
from headless_cad.schema import CadSpec, HoleSpec
from headless_cad.standards import (
    get_tool_access_diameter,
    infer_clearance_thread,
    is_non_preferred_metric_thread,
    is_preferred_thread,
    match_standard_diameter,
    match_standard_diameter_for_process,
    nearest_standard_diameter,
    normalize_thread,
)

if TYPE_CHECKING:
    from headless_cad.design_api import DesignBundle

Severity = Literal["PASS", "WARNING", "FAIL"]
BORE_TOLERANCE_MM = 0.05
INTERFERENCE_VOLUME_THRESHOLD_MM3 = 1e-3
MIN_EDGE_MARGIN_RATIO = 1.5
CNC_HIGH_REMOVAL_RATIO = 0.75
_BBOX_EPS = 1e-6


@dataclass
class Finding:
    """Single diagnostic message emitted by a verification gate."""

    gate: str
    severity: Severity
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class DetectedBore:
    """A full-360-degree concave cylindrical bore extracted from B-Rep geometry."""

    part_name: str
    diameter: float
    axis_point: tuple[float, float, float]
    axis_dir: tuple[float, float, float]
    angular_span_rad: float
    axial_span_mm: float = 0.0


@dataclass
class DetectedBend:
    """A concave partial cylindrical bend face extracted from B-Rep geometry."""

    part_name: str
    inner_radius: float
    angle_rad: float
    axis_point: tuple[float, float, float]
    axis_dir: tuple[float, float, float]
    axial_span_mm: float


@dataclass
class DetectedSlot:
    """An obround (stadium) slot formed by two opposing 180-deg concave half-cylinders."""

    part_name: str
    width: float
    slot_length: float
    elongation_mm: float
    center: tuple[float, float, float]
    axis_dir: tuple[float, float, float]
    slot_dir: tuple[float, float, float]
    axial_span_mm: float


@dataclass
class InterferenceIssue:
    """Detected volumetric interference between two placed parts."""

    part_a: str
    part_b: str
    volume_mm3: float
    center: tuple[float, float, float]


@dataclass
class GateResult:
    """Result summary for an individual verification gate."""

    name: str
    passed: bool
    findings: list[Finding] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARNING")

    @property
    def failure_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "FAIL")


@dataclass
class VerificationReport:
    """Combined verification report across Gate 1, Gate 2, optional Gate 3 & DFM."""

    project: str
    passed: bool
    strict: bool
    gate1_standards: GateResult
    gate2_interference: GateResult
    gate3_scan: GateResult | None = None
    gate4_dfm: GateResult | None = None

    def _active_gates(self) -> list[GateResult]:
        gates = [self.gate1_standards, self.gate2_interference]
        if self.gate3_scan is not None:
            gates.append(self.gate3_scan)
        if self.gate4_dfm is not None:
            gates.append(self.gate4_dfm)
        return gates

    def to_dict(self) -> dict[str, Any]:
        def _gate_dict(g: GateResult) -> dict[str, Any]:
            return {
                "name": g.name,
                "passed": g.passed,
                "warning_count": g.warning_count,
                "failure_count": g.failure_count,
                "findings": [asdict(f) for f in g.findings],
                "metadata": g.metadata,
            }

        data: dict[str, Any] = {
            "project": self.project,
            "passed": self.passed,
            "strict": self.strict,
            "gate1_standards": _gate_dict(self.gate1_standards),
            "gate2_interference": _gate_dict(self.gate2_interference),
        }
        if self.gate3_scan is not None:
            data["gate3_scan"] = _gate_dict(self.gate3_scan)
        if self.gate4_dfm is not None:
            data["gate4_dfm"] = _gate_dict(self.gate4_dfm)
        return data

    def format_summary(self) -> str:
        lines = [
            f"Verification Report for '{self.project}' (strict={self.strict}): "
            f"{'PASS' if self.passed else 'FAIL'}",
        ]
        for gate in self._active_gates():
            status = "PASS" if gate.passed else "FAIL"
            lines.append(
                f"  [{status}] {gate.name} "
                f"(failures={gate.failure_count}, warnings={gate.warning_count})"
            )
            for f in gate.findings:
                lines.append(f"    - {f.severity}: {f.message}")
        return "\n".join(lines)


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: tuple[float, float, float]) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _cross_norm(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> float:
    return _norm(_cross(a, b))


def _orthonormal_basis(
    axis: tuple[float, float, float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return two unit vectors perpendicular to `axis`."""
    ax_len = _norm(axis)
    if ax_len < 1e-9:
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    d = (axis[0] / ax_len, axis[1] / ax_len, axis[2] / ax_len)
    ref = (1.0, 0.0, 0.0) if abs(d[0]) < 0.8 else (0.0, 1.0, 0.0)
    u_raw = _cross(d, ref)
    u_len = _norm(u_raw)
    u = (u_raw[0] / u_len, u_raw[1] / u_len, u_raw[2] / u_len)
    v = _cross(d, u)
    return u, v


def _collect_concave_cylinder_groups(
    shape: Part | Solid | Compound,
) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []

    for face in shape.faces():
        if face.geom_type != GeomType.CYLINDER:
            continue

        adaptor = BRepAdaptor_Surface(face.wrapped)
        cyl = adaptor.Cylinder()
        radius = float(cyl.Radius())
        ax = cyl.Axis()
        loc = ax.Location()
        d = ax.Direction()
        ax_loc = (float(loc.X()), float(loc.Y()), float(loc.Z()))
        ax_dir = (float(d.X()), float(d.Y()), float(d.Z()))

        u1 = float(adaptor.FirstUParameter())
        u2 = float(adaptor.LastUParameter())
        v1 = float(adaptor.FirstVParameter())
        v2 = float(adaptor.LastVParameter())
        du = abs(u2 - u1)

        p = face.position_at(0.5, 0.5)
        n = face.normal_at(p)
        p_vec = (float(p.X), float(p.Y), float(p.Z))
        n_vec = (float(n.X), float(n.Y), float(n.Z))
        rel = _sub(p_vec, ax_loc)
        proj = _dot(rel, ax_dir)
        radial = (
            rel[0] - proj * ax_dir[0],
            rel[1] - proj * ax_dir[1],
            rel[2] - proj * ax_dir[2],
        )
        if _dot(n_vec, radial) >= 0.0:
            continue

        p_v1 = (
            ax_loc[0] + v1 * ax_dir[0],
            ax_loc[1] + v1 * ax_dir[1],
            ax_loc[2] + v1 * ax_dir[2],
        )
        p_v2 = (
            ax_loc[0] + v2 * ax_dir[0],
            ax_loc[1] + v2 * ax_dir[1],
            ax_loc[2] + v2 * ax_dir[2],
        )
        segments.append(
            {
                "radius": radius,
                "ax_loc": ax_loc,
                "ax_dir": ax_dir,
                "du": du,
                "p_v1": p_v1,
                "p_v2": p_v2,
            }
        )

    groups: list[dict[str, Any]] = []
    for seg in segments:
        matched_group: dict[str, Any] | None = None
        for grp in groups:
            if abs(grp["radius"] - seg["radius"]) > 1e-3:
                continue
            g_dir = grp["ax_dir"]
            if abs(_dot(g_dir, seg["ax_dir"])) < 1.0 - 1e-4:
                continue
            dist_to_axis = _cross_norm(_sub(seg["ax_loc"], grp["ax_loc"]), g_dir)
            if dist_to_axis > 1e-3:
                continue
            s1 = _dot(_sub(seg["p_v1"], grp["ax_loc"]), g_dir)
            s2 = _dot(_sub(seg["p_v2"], grp["ax_loc"]), g_dir)
            s_lo, s_hi = min(s1, s2), max(s1, s2)
            if max(grp["s_lo"], s_lo) <= min(grp["s_hi"], s_hi) + 1e-2:
                matched_group = grp
                grp["du"] += seg["du"]
                grp["s_lo"] = min(grp["s_lo"], s_lo)
                grp["s_hi"] = max(grp["s_hi"], s_hi)
                break

        if matched_group is None:
            g_dir = seg["ax_dir"]
            s1 = _dot(_sub(seg["p_v1"], seg["ax_loc"]), g_dir)
            s2 = _dot(_sub(seg["p_v2"], seg["ax_loc"]), g_dir)
            groups.append(
                {
                    "radius": seg["radius"],
                    "ax_loc": seg["ax_loc"],
                    "ax_dir": g_dir,
                    "du": seg["du"],
                    "s_lo": min(s1, s2),
                    "s_hi": max(s1, s2),
                }
            )
    return groups


def extract_cylindrical_bores(
    shape: Part | Solid | Compound, part_name: str = "part"
) -> list[DetectedBore]:
    """Extract full-360-degree concave cylindrical bores from B-Rep faces."""
    groups = _collect_concave_cylinder_groups(shape)
    bores: list[DetectedBore] = []
    for grp in groups:
        if grp["du"] >= 2.0 * math.pi - 0.1:
            mid_s = 0.5 * (grp["s_lo"] + grp["s_hi"])
            g_loc = grp["ax_loc"]
            g_dir = grp["ax_dir"]
            center_pt = (
                round(g_loc[0] + mid_s * g_dir[0], 4),
                round(g_loc[1] + mid_s * g_dir[1], 4),
                round(g_loc[2] + mid_s * g_dir[2], 4),
            )
            bores.append(
                DetectedBore(
                    part_name=part_name,
                    diameter=round(2.0 * grp["radius"], 6),
                    axis_point=center_pt,
                    axis_dir=(
                        round(g_dir[0], 6),
                        round(g_dir[1], 6),
                        round(g_dir[2], 6),
                    ),
                    angular_span_rad=grp["du"],
                    axial_span_mm=round(float(grp["s_hi"] - grp["s_lo"]), 4),
                )
            )
    return bores


def extract_concave_bends(
    shape: Part | Solid | Compound, part_name: str = "part"
) -> list[DetectedBend]:
    """Extract partial concave cylindrical bend faces (30 deg .. 175 deg)."""
    groups = _collect_concave_cylinder_groups(shape)
    bends: list[DetectedBend] = []
    for grp in groups:
        if math.radians(25.0) <= grp["du"] <= math.radians(175.0):
            mid_s = 0.5 * (grp["s_lo"] + grp["s_hi"])
            g_loc = grp["ax_loc"]
            g_dir = grp["ax_dir"]
            center_pt = (
                round(g_loc[0] + mid_s * g_dir[0], 4),
                round(g_loc[1] + mid_s * g_dir[1], 4),
                round(g_loc[2] + mid_s * g_dir[2], 4),
            )
            bends.append(
                DetectedBend(
                    part_name=part_name,
                    inner_radius=round(float(grp["radius"]), 4),
                    angle_rad=float(grp["du"]),
                    axis_point=center_pt,
                    axis_dir=(
                        round(g_dir[0], 6),
                        round(g_dir[1], 6),
                        round(g_dir[2], 6),
                    ),
                    axial_span_mm=round(float(grp["s_hi"] - grp["s_lo"]), 4),
                )
            )
    return bends


def audit_brep_holes(
    shape: Part | Solid | Compound,
    part_name: str = "part",
    allowed_diameters: list[float] | None = None,
    tolerance: float = BORE_TOLERANCE_MM,
    process: str = "cnc",
    clearance_oversize_pct: float | None = None,
) -> tuple[list[DetectedBore], list[Finding]]:
    """Audit all concave full cylindrical bores on a solid against ISO 273 standards."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    bores = extract_cylindrical_bores(shape, part_name=part_name)
    findings: list[Finding] = []
    exempt_diameters = allowed_diameters or []

    for bore in bores:
        is_exempt = any(abs(bore.diameter - d) <= tolerance for d in exempt_diameters)
        if is_exempt:
            continue

        matches = match_standard_diameter_for_process(
            bore.diameter,
            process=process,
            tolerance=tolerance,
            clearance_oversize_pct=clearance_oversize_pct,
        )
        if not matches:
            nearest_d, nearest_label = nearest_standard_diameter(bore.diameter)
            findings.append(
                Finding(
                    gate=gate_name,
                    severity="FAIL",
                    message=(
                        f"B-Rep non-standard bore Ø{bore.diameter:.2f} mm detected on "
                        f"'{part_name}' at {bore.axis_point} (nearest ISO 273: "
                        f"Ø{nearest_d:.2f} mm [{nearest_label}])."
                    ),
                    details={
                        "code": "NON_STANDARD_BORE",
                        "layer": "brep",
                        "part": part_name,
                        "diameter_mm": bore.diameter,
                        "axis_point": bore.axis_point,
                        "nearest_standard_mm": nearest_d,
                        "nearest_standard_label": nearest_label,
                    },
                )
            )
    return bores, findings


def check_solid_connectivity(
    shape: Part | Solid | Compound,
    part_name: str,
    allow_multi_solid: bool = False,
) -> list[Finding]:
    """Verify that a named part consists of a single connected solid unless opted out."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    solids = _extract_solids(shape)
    if len(solids) == 0:
        return [
            Finding(
                gate=gate_name,
                severity="FAIL",
                message=f"Part '{part_name}' contains 0 valid B-Rep solids.",
                details={"code": "ERR_EMPTY_SOLID", "part": part_name},
            )
        ]

    if len(solids) == 1 or allow_multi_solid:
        return []

    solid_bboxes: list[dict[str, Any]] = []
    bboxes = []
    for idx, s in enumerate(solids):
        bb = s.bounding_box()
        bboxes.append(bb)
        solid_bboxes.append(
            {
                "index": idx,
                "volume_mm3": round(float(s.volume), 3),
                "min": [round(float(bb.min.X), 3), round(float(bb.min.Y), 3), round(float(bb.min.Z), 3)],
                "max": [round(float(bb.max.X), 3), round(float(bb.max.Y), 3), round(float(bb.max.Z), 3)],
            }
        )

    min_gap = float("inf")
    for i in range(len(bboxes)):
        for j in range(i + 1, len(bboxes)):
            a, b = bboxes[i], bboxes[j]
            dx = max(0.0, float(a.min.X) - float(b.max.X), float(b.min.X) - float(a.max.X))
            dy = max(0.0, float(a.min.Y) - float(b.max.Y), float(b.min.Y) - float(a.max.Y))
            dz = max(0.0, float(a.min.Z) - float(b.max.Z), float(b.min.Z) - float(a.max.Z))
            gap = math.sqrt(dx * dx + dy * dy + dz * dz)
            if gap < min_gap:
                min_gap = gap

    return [
        Finding(
            gate=gate_name,
            severity="FAIL",
            message=(
                f"Disconnected solid detected on '{part_name}': found {len(solids)} separate "
                f"solids (min bbox gap={min_gap:.2f} mm). Ensure loft/sweep/flanges fuse into 1 solid."
            ),
            details={
                "code": "ERR_DISCONNECTED_SOLID",
                "part": part_name,
                "solid_count": len(solids),
                "solid_bboxes": solid_bboxes,
                "min_gap_mm": round(min_gap, 4),
            },
        )
    ]


def extract_obround_slots(
    shape: Part | Solid | Compound, part_name: str = "part"
) -> list[DetectedSlot]:
    """Detect obround (stadium) slots by pairing opposing 180-degree concave half-cylinders."""
    groups = _collect_concave_cylinder_groups(shape)
    halves: list[dict[str, Any]] = []
    for grp in groups:
        if abs(grp["du"] - math.pi) <= 0.25:
            mid_s = 0.5 * (grp["s_lo"] + grp["s_hi"])
            g_loc = grp["ax_loc"]
            g_dir = grp["ax_dir"]
            center_pt = (
                g_loc[0] + mid_s * g_dir[0],
                g_loc[1] + mid_s * g_dir[1],
                g_loc[2] + mid_s * g_dir[2],
            )
            halves.append(
                {
                    "radius": float(grp["radius"]),
                    "ax_dir": g_dir,
                    "center": center_pt,
                    "span": float(grp["s_hi"] - grp["s_lo"]),
                }
            )

    candidate_pairs: list[tuple[float, int, int, tuple[float, float, float]]] = []
    for i in range(len(halves)):
        for j in range(i + 1, len(halves)):
            hi, hj = halves[i], halves[j]
            if abs(hi["radius"] - hj["radius"]) > 1e-3:
                continue
            if abs(_dot(hi["ax_dir"], hj["ax_dir"])) < 1.0 - 1e-4:
                continue
            if abs(hi["span"] - hj["span"]) > 0.1:
                continue
            diff = _sub(hj["center"], hi["center"])
            along = _dot(diff, hi["ax_dir"])
            if abs(along) > 0.1:
                continue
            planar = (
                diff[0] - along * hi["ax_dir"][0],
                diff[1] - along * hi["ax_dir"][1],
                diff[2] - along * hi["ax_dir"][2],
            )
            sep = _norm(planar)
            if sep > 0.1:
                candidate_pairs.append((sep, i, j, planar))

    candidate_pairs.sort(key=lambda item: item[0])
    used: set[int] = set()
    slots: list[DetectedSlot] = []
    for sep, i, j, planar in candidate_pairs:
        if i in used or j in used:
            continue
        used.add(i)
        used.add(j)
        hi, hj = halves[i], halves[j]
        w = round(2.0 * hi["radius"], 6)
        c = (
            round(0.5 * (hi["center"][0] + hj["center"][0]), 4),
            round(0.5 * (hi["center"][1] + hj["center"][1]), 4),
            round(0.5 * (hi["center"][2] + hj["center"][2]), 4),
        )
        s_dir = (
            round(planar[0] / sep, 6),
            round(planar[1] / sep, 6),
            round(planar[2] / sep, 6),
        )
        slots.append(
            DetectedSlot(
                part_name=part_name,
                width=w,
                slot_length=round(w + sep, 4),
                elongation_mm=round(sep, 4),
                center=c,
                axis_dir=(
                    round(hi["ax_dir"][0], 6),
                    round(hi["ax_dir"][1], 6),
                    round(hi["ax_dir"][2], 6),
                ),
                slot_dir=s_dir,
                axial_span_mm=round(hi["span"], 4),
            )
        )
    return slots


def audit_brep_slots(
    shape: Part | Solid | Compound,
    part_name: str = "part",
    allowed_diameters: list[float] | None = None,
    tolerance: float = BORE_TOLERANCE_MM,
    process: str = "cnc",
    clearance_oversize_pct: float | None = None,
) -> tuple[list[DetectedSlot], list[Finding]]:
    """Audit detected obround slot widths against ISO 273 clearance hole standards."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    slots = extract_obround_slots(shape, part_name=part_name)
    findings: list[Finding] = []
    exempt = allowed_diameters or []

    for slot in slots:
        if any(abs(slot.width - d) <= tolerance for d in exempt):
            continue
        matches = match_standard_diameter_for_process(
            slot.width,
            process=process,
            tolerance=tolerance,
            clearance_oversize_pct=clearance_oversize_pct,
        )
        if not matches:
            nearest_d, nearest_label = nearest_standard_diameter(slot.width)
            findings.append(
                Finding(
                    gate=gate_name,
                    severity="FAIL",
                    message=(
                        f"B-Rep non-standard slot width {slot.width:.2f} mm (L={slot.slot_length:.2f} mm) "
                        f"detected on '{part_name}' at {slot.center} (nearest ISO 273: "
                        f"Ø{nearest_d:.2f} mm [{nearest_label}])."
                    ),
                    details={
                        "code": "NON_STANDARD_SLOT_WIDTH",
                        "layer": "brep",
                        "part": part_name,
                        "width_mm": slot.width,
                        "slot_length_mm": slot.slot_length,
                        "center": slot.center,
                        "nearest_standard_mm": nearest_d,
                        "nearest_standard_label": nearest_label,
                    },
                )
            )
    return slots, findings


def _point_inside_other_bore(
    pt: tuple[float, float, float],
    self_bore: DetectedBore,
    all_bores: list[DetectedBore],
) -> bool:
    for other in all_bores:
        if other is self_bore:
            continue
        rel = _sub(pt, other.axis_point)
        along = _dot(rel, other.axis_dir)
        half_span = 0.5 * other.axial_span_mm + 0.25
        if abs(along) > half_span:
            continue
        radial = _cross_norm(rel, other.axis_dir)
        if radial <= 0.5 * other.diameter + 0.1:
            return True
    return False


def check_edge_margin(
    part_solid: Part | Solid,
    bores: list[DetectedBore],
    part_name: str,
    min_ratio: float = MIN_EDGE_MARGIN_RATIO,
) -> list[Finding]:
    """Check whether every hole center has >= 1.5*D distance to the part outer edge."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    findings: list[Finding] = []
    if not bores:
        return findings

    classifier = BRepClass3d_SolidClassifier(part_solid.wrapped)
    num_rays = 72

    for bore in bores:
        d = bore.diameter
        r_hole = 0.5 * d
        required_center_dist = min_ratio * d
        if required_center_dist <= r_hole + 0.15:
            continue

        u, v = _orthonormal_basis(bore.axis_dir)
        min_edge_dist = float("inf")
        best_dir: tuple[float, float, float] | None = None

        steps = 12
        for k in range(num_rays):
            theta = (2.0 * math.pi * k) / num_rays
            ct, st = math.cos(theta), math.sin(theta)
            r_dir = (
                ct * u[0] + st * v[0],
                ct * u[1] + st * v[1],
                ct * u[2] + st * v[2],
            )
            # First sample just outside the bore wall to confirm material surrounds it
            hit_out_at: float | None = None
            for s_idx in range(1, steps + 1):
                r_test = r_hole + 0.15 + (required_center_dist - r_hole - 0.15) * (
                    s_idx / steps
                )
                pt = (
                    bore.axis_point[0] + r_test * r_dir[0],
                    bore.axis_point[1] + r_test * r_dir[1],
                    bore.axis_point[2] + r_test * r_dir[2],
                )
                classifier.Perform(gp_Pnt(pt[0], pt[1], pt[2]), 1e-4)
                if classifier.State() == TopAbs_OUT:
                    if _point_inside_other_bore(pt, bore, bores):
                        continue
                    hit_out_at = r_test
                    break

            if hit_out_at is not None:
                # Binary search between r_hole and hit_out_at for exact edge distance
                lo = r_hole + 0.05
                hi = hit_out_at
                for _ in range(10):
                    mid = 0.5 * (lo + hi)
                    pt_m = (
                        bore.axis_point[0] + mid * r_dir[0],
                        bore.axis_point[1] + mid * r_dir[1],
                        bore.axis_point[2] + mid * r_dir[2],
                    )
                    classifier.Perform(gp_Pnt(pt_m[0], pt_m[1], pt_m[2]), 1e-4)
                    if classifier.State() == TopAbs_OUT and not _point_inside_other_bore(
                        pt_m, bore, bores
                    ):
                        hi = mid
                    else:
                        lo = mid
                if hi < min_edge_dist:
                    min_edge_dist = hi
                    best_dir = r_dir

        if min_edge_dist < required_center_dist - 1e-2:
            findings.append(
                Finding(
                    gate=gate_name,
                    severity="WARNING",
                    message=(
                        f"Low hole edge margin on '{part_name}' bore Ø{d:.2f} mm at "
                        f"{bore.axis_point}: edge distance {min_edge_dist:.2f} mm < "
                        f"1.5*D ({required_center_dist:.2f} mm)."
                    ),
                    details={
                        "code": "EDGE_MARGIN_TOO_SMALL",
                        "part": part_name,
                        "diameter_mm": round(d, 3),
                        "axis_point": bore.axis_point,
                        "edge_margin_mm": round(min_edge_dist, 3),
                        "required_margin_mm": round(required_center_dist, 3),
                        "direction": best_dir,
                    },
                )
            )
    return findings


def _transform_to_axis(
    start: tuple[float, float, float], axis_dir: tuple[float, float, float]
) -> Pos:
    """Build a transform aligning +Z of a Cylinder to `axis_dir` starting at `start`."""
    ax_len = _norm(axis_dir)
    dz = (axis_dir[0] / ax_len, axis_dir[1] / ax_len, axis_dir[2] / ax_len)
    z_axis = (0.0, 0.0, 1.0)
    dot_z = max(-1.0, min(1.0, _dot(z_axis, dz)))
    if dot_z > 1.0 - 1e-6:
        return Pos(*start)
    if dot_z < -1.0 + 1e-6:
        return Pos(*start) * Rot(180.0, 0.0, 0.0)
    from build123d import Location, Plane, Vector

    u, _ = _orthonormal_basis(dz)
    plane = Plane(origin=Vector(*start), x_dir=Vector(*u), z_dir=Vector(*dz))
    return Location(plane)


def _cylinder_intersects_solid(
    cyl: Part, solid: Part | Solid, vol_threshold: float = 1e-2
) -> bool:
    inter = cyl.intersect(solid)
    solids = _extract_solids(inter)
    vol = sum(float(s.volume) for s in solids)
    return vol > vol_threshold


def _resolve_clearance_thread_for_bore(
    bore: DetectedBore,
    hole_specs: list[HoleSpec] | None,
    functional_diameters: list[float],
) -> str | None:
    if any(abs(bore.diameter - fd) <= BORE_TOLERANCE_MM for fd in functional_diameters):
        return None
    if hole_specs:
        # Match declared hole spec by diameter (prefer exact/closest match)
        matched_holes = [
            h
            for h in hole_specs
            if abs(h.resolved_diameter() - bore.diameter) <= BORE_TOLERANCE_MM
        ]
        if matched_holes:
            # If all matching specs are tapped or functional_bore, skip tool access check
            clearance_matches = [
                h
                for h in matched_holes
                if h.kind == "clearance" and not h.functional_bore and h.thread
            ]
            if not clearance_matches:
                return None
            return normalize_thread(clearance_matches[0].thread or "")
    return infer_clearance_thread(bore.diameter, tolerance=BORE_TOLERANCE_MM)


def check_fastener_tool_access(
    part_name: str,
    part_solid: Part | Solid,
    bores: list[DetectedBore],
    all_parts: dict[str, Part | Solid],
    hole_specs: list[HoleSpec] | None = None,
    functional_diameters: list[float] | None = None,
    strict: bool = False,
) -> list[Finding]:
    """Check ISO 4762 screw-head + Allen wrench clearance along clearance-bore axes."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    findings: list[Finding] = []
    func_ds = functional_diameters or []
    probe_length = 20.0
    end_offset = 0.25

    for bore in bores:
        thread = _resolve_clearance_thread_for_bore(bore, hole_specs, func_ds)
        if thread is None:
            continue
        try:
            d_tool = get_tool_access_diameter(thread, margin_mm=2.0)
        except ValueError:
            continue

        span = bore.axial_span_mm if bore.axial_span_mm > 0.1 else 2.0
        half_span = 0.5 * span
        ax = bore.axis_dir

        self_blocked_sides: list[str] = []
        total_blocked_sides: list[str] = []
        blocked_by: list[str] = []

        for side_label, sign in (("+axis", 1.0), ("-axis", -1.0)):
            dir_vec = (sign * ax[0], sign * ax[1], sign * ax[2])
            start = (
                bore.axis_point[0] + (half_span + end_offset) * dir_vec[0],
                bore.axis_point[1] + (half_span + end_offset) * dir_vec[1],
                bore.axis_point[2] + (half_span + end_offset) * dir_vec[2],
            )
            cyl = Cylinder(
                radius=0.5 * d_tool,
                height=probe_length,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            ).moved(_transform_to_axis(start, dir_vec))

            hit_self = _cylinder_intersects_solid(cyl, part_solid)
            if hit_self:
                self_blocked_sides.append(side_label)
                total_blocked_sides.append(side_label)
                blocked_by.append(part_name)
                continue

            hit_other = False
            for other_name, other_solid in all_parts.items():
                if other_name == part_name:
                    continue
                if _cylinder_intersects_solid(cyl, other_solid):
                    hit_other = True
                    blocked_by.append(other_name)
                    break
            if hit_other:
                total_blocked_sides.append(side_label)

        if self_blocked_sides or len(total_blocked_sides) >= 2:
            sev: Severity = "FAIL" if strict else "WARNING"
            reason = (
                f"self-geometry collision on {self_blocked_sides}"
                if self_blocked_sides
                else f"both bore ends blocked by {sorted(set(blocked_by))}"
            )
            findings.append(
                Finding(
                    gate=gate_name,
                    severity=sev,
                    message=(
                        f"Fastener/wrench tool access obstructed on '{part_name}' {thread} "
                        f"clearance bore Ø{bore.diameter:.2f} mm at {bore.axis_point} "
                        f"(tool Ø{d_tool:.1f} mm): {reason}."
                    ),
                    details={
                        "code": "TOOL_ACCESS_OBSTRUCTED",
                        "part": part_name,
                        "thread": thread,
                        "tool_diameter_mm": d_tool,
                        "axis_point": bore.axis_point,
                        "self_blocked_sides": self_blocked_sides,
                        "total_blocked_sides": total_blocked_sides,
                        "blocked_by": sorted(set(blocked_by)),
                    },
                )
            )
    return findings


def check_standards_gate(
    spec: CadSpec,
    build_result: BuildResult | None = None,
    strict: bool = False,
    tolerance: float = BORE_TOLERANCE_MM,
) -> GateResult:
    """Run Gate 1 across both spec definitions and built B-Rep geometry."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    findings: list[Finding] = []
    exempt_by_part: dict[str, list[float]] = {}
    functional_by_part: dict[str, list[float]] = {}

    # 1. Spec-layer audit
    for part in spec.parts:
        exempt_diameters: list[float] = []
        func_diameters: list[float] = []
        for hole in part.holes:
            if hole.functional_bore:
                d_func = hole.resolved_diameter()
                exempt_diameters.append(d_func)
                func_diameters.append(d_func)

            if hole.kind in ("clearance", "tapped") and hole.thread is not None:
                norm = normalize_thread(hole.thread)
                if is_preferred_thread(norm):
                    if hole.diameter is not None and not hole.functional_bore:
                        if hole.kind == "clearance":
                            matched = match_standard_diameter_for_process(
                                hole.diameter,
                                process=spec.process,
                                tolerance=tolerance,
                                clearance_oversize_pct=spec.clearance_oversize_pct,
                            )
                        else:
                            matched = match_standard_diameter(
                                hole.diameter, tolerance=tolerance
                            )
                        if not matched:
                            nearest_d, nearest_label = nearest_standard_diameter(
                                hole.diameter
                            )
                            findings.append(
                                Finding(
                                    gate=gate_name,
                                    severity="FAIL",
                                    message=(
                                        f"Hole '{part.name}.{hole.id}' specifies non-standard "
                                        f"override diameter Ø{hole.diameter:.2f} mm "
                                        f"(nearest ISO 273: Ø{nearest_d:.2f} mm [{nearest_label}])."
                                    ),
                                    details={
                                        "layer": "spec",
                                        "part": part.name,
                                        "hole_id": hole.id,
                                        "diameter_mm": hole.diameter,
                                    },
                                )
                            )
                elif is_non_preferred_metric_thread(norm):
                    severity: Severity = "FAIL" if strict else "WARNING"
                    findings.append(
                        Finding(
                            gate=gate_name,
                            severity=severity,
                            message=(
                                f"Hole '{part.name}.{hole.id}' uses non-preferred ISO thread "
                                f"'{norm}' (not in ISO 262 preferred series; machine shops may "
                                f"lack standard taps/fasteners)."
                            ),
                            details={
                                "layer": "spec",
                                "part": part.name,
                                "hole_id": hole.id,
                                "thread": norm,
                                "strict": strict,
                            },
                        )
                    )
                    if not strict:
                        exempt_diameters.append(hole.resolved_diameter())
                else:
                    findings.append(
                        Finding(
                            gate=gate_name,
                            severity="FAIL",
                            message=(
                                f"Hole '{part.name}.{hole.id}' specifies unrecognized/non-ISO "
                                f"thread '{hole.thread}'."
                            ),
                            details={
                                "layer": "spec",
                                "part": part.name,
                                "hole_id": hole.id,
                                "thread": hole.thread,
                            },
                        )
                    )
            else:
                d = hole.resolved_diameter()
                if not hole.functional_bore and not match_standard_diameter(
                    d, tolerance=tolerance
                ):
                    nearest_d, nearest_label = nearest_standard_diameter(d)
                    findings.append(
                        Finding(
                            gate=gate_name,
                            severity="FAIL",
                            message=(
                                f"Hole '{part.name}.{hole.id}' has non-standard diameter "
                                f"Ø{d:.2f} mm without functional_bore=true "
                                f"(nearest ISO 273: Ø{nearest_d:.2f} mm [{nearest_label}])."
                            ),
                            details={
                                "layer": "spec",
                                "part": part.name,
                                "hole_id": hole.id,
                                "diameter_mm": d,
                            },
                        )
                    )

        exempt_by_part[part.name] = exempt_diameters
        functional_by_part[part.name] = func_diameters

    # 2. B-Rep geometry-layer audit + Connectivity + Slots + Edge margin + Tool access
    all_bores: list[dict[str, Any]] = []
    all_slots: list[dict[str, Any]] = []
    if build_result is not None:
        placed_map: dict[str, Part | Solid] = {
            p.name: p.solid for p in build_result.placed_parts
        }
        for placed in build_result.placed_parts:
            findings.extend(check_solid_connectivity(placed.solid, placed.name))
            exempt = exempt_by_part.get(placed.part_name, [])
            bores, brep_findings = audit_brep_holes(
                placed.solid,
                part_name=placed.name,
                allowed_diameters=exempt,
                tolerance=tolerance,
                process=spec.process,
                clearance_oversize_pct=spec.clearance_oversize_pct,
            )
            slots, slot_findings = audit_brep_slots(
                placed.solid,
                part_name=placed.name,
                allowed_diameters=exempt,
                tolerance=tolerance,
                process=spec.process,
                clearance_oversize_pct=spec.clearance_oversize_pct,
            )
            findings.extend(brep_findings)
            findings.extend(slot_findings)
            findings.extend(check_edge_margin(placed.solid, bores, placed.name))
            findings.extend(
                check_fastener_tool_access(
                    part_name=placed.name,
                    part_solid=placed.solid,
                    bores=bores,
                    all_parts=placed_map,
                    hole_specs=placed.spec.holes,
                    functional_diameters=functional_by_part.get(placed.part_name, []),
                    strict=strict,
                )
            )
            for b in bores:
                all_bores.append(asdict(b))
            for s in slots:
                all_slots.append(asdict(s))

    has_fail = any(f.severity == "FAIL" for f in findings)
    if not findings:
        findings.append(
            Finding(
                gate=gate_name,
                severity="PASS",
                message="All spec threads/holes and B-Rep bores conform to ISO 262 / ISO 273.",
            )
        )

    return GateResult(
        name=gate_name,
        passed=not has_fail,
        findings=findings,
        metadata={"detected_bores": all_bores, "detected_slots": all_slots},
    )


def check_standards_gate_for_bundle(
    bundle: DesignBundle,
    strict: bool = False,
    tolerance: float = BORE_TOLERANCE_MM,
) -> tuple[GateResult, dict[str, list[DetectedBore]]]:
    """Run Gate 1 directly on a v0.2 DesignBundle (connectivity, bores, slots, edge margin, tool access)."""
    gate_name = "Gate 1: ISO Fasteners & Bore Audit"
    findings: list[Finding] = []
    all_bores: list[dict[str, Any]] = []
    all_slots: list[dict[str, Any]] = []
    bores_by_part: dict[str, list[DetectedBore]] = {}

    for part_name, part_solid in bundle.parts.items():
        findings.extend(
            check_solid_connectivity(
                part_solid,
                part_name,
                allow_multi_solid=(part_name in bundle.allow_multi_solid_parts),
            )
        )
        func_specs = bundle.parsed_functional_bores(part_name)
        func_ds = [fb.diameter for fb in func_specs]
        bores, brep_findings = audit_brep_holes(
            part_solid,
            part_name=part_name,
            allowed_diameters=func_ds,
            tolerance=tolerance,
            process=bundle.process,
            clearance_oversize_pct=bundle.clearance_oversize_pct,
        )
        slots, slot_findings = audit_brep_slots(
            part_solid,
            part_name=part_name,
            allowed_diameters=func_ds,
            tolerance=tolerance,
            process=bundle.process,
            clearance_oversize_pct=bundle.clearance_oversize_pct,
        )
        bores_by_part[part_name] = bores
        findings.extend(brep_findings)
        findings.extend(slot_findings)
        findings.extend(check_edge_margin(part_solid, bores, part_name))
        findings.extend(
            check_fastener_tool_access(
                part_name=part_name,
                part_solid=part_solid,
                bores=bores,
                all_parts=bundle.parts,
                hole_specs=bundle.hole_annotations.get(part_name),
                functional_diameters=func_ds,
                strict=strict,
            )
        )
        for b in bores:
            all_bores.append(asdict(b))
        for s in slots:
            all_slots.append(asdict(s))

    has_fail = any(f.severity == "FAIL" for f in findings)
    if not findings:
        findings.append(
            Finding(
                gate=gate_name,
                severity="PASS",
                message="All B-Rep solids, bores, slots, edge margins, and tool clearances conform to ISO standards.",
            )
        )

    return (
        GateResult(
            name=gate_name,
            passed=not has_fail,
            findings=findings,
            metadata={"detected_bores": all_bores, "detected_slots": all_slots},
        ),
        bores_by_part,
    )


def _bboxes_overlap(a: PlacedPart, b: PlacedPart) -> bool:
    bb_a = a.solid.bounding_box()
    bb_b = b.solid.bounding_box()
    if bb_a.max.X < bb_b.min.X - _BBOX_EPS or bb_b.max.X < bb_a.min.X - _BBOX_EPS:
        return False
    if bb_a.max.Y < bb_b.min.Y - _BBOX_EPS or bb_b.max.Y < bb_a.min.Y - _BBOX_EPS:
        return False
    if bb_a.max.Z < bb_b.min.Z - _BBOX_EPS or bb_b.max.Z < bb_a.min.Z - _BBOX_EPS:
        return False
    return True


def _extract_solids(shape: Any) -> list[Solid]:
    if shape is None:
        return []
    if isinstance(shape, Solid):
        return [shape]
    if hasattr(shape, "solids"):
        return list(shape.solids())
    return []


def check_interference_gate(
    placed_parts: list[PlacedPart],
    volume_threshold: float = INTERFERENCE_VOLUME_THRESHOLD_MM3,
) -> GateResult:
    """Run Gate 2: broad-phase bounding box culling + narrow-phase B-Rep intersection."""
    gate_name = "Gate 2: OCCT Interference Check"
    findings: list[Finding] = []
    issues: list[InterferenceIssue] = []
    broad_skipped = 0
    narrow_checked = 0

    n = len(placed_parts)
    for i in range(n):
        for j in range(i + 1, n):
            part_a = placed_parts[i]
            part_b = placed_parts[j]
            if not _bboxes_overlap(part_a, part_b):
                broad_skipped += 1
                continue

            narrow_checked += 1
            inter = part_a.solid.intersect(part_b.solid)
            solids = _extract_solids(inter)
            total_vol = sum(float(s.volume) for s in solids)

            if total_vol > volume_threshold:
                wx = wy = wz = 0.0
                for s in solids:
                    v = float(s.volume)
                    c = s.center()
                    wx += v * float(c.X)
                    wy += v * float(c.Y)
                    wz += v * float(c.Z)
                center = (
                    round(wx / total_vol, 4),
                    round(wy / total_vol, 4),
                    round(wz / total_vol, 4),
                )
                issue = InterferenceIssue(
                    part_a=part_a.name,
                    part_b=part_b.name,
                    volume_mm3=round(total_vol, 6),
                    center=center,
                )
                issues.append(issue)
                findings.append(
                    Finding(
                        gate=gate_name,
                        severity="FAIL",
                        message=(
                            f"Solid interference between '{part_a.name}' and '{part_b.name}': "
                            f"volume={total_vol:.4f} mm^3 at center {center}."
                        ),
                        details=asdict(issue),
                    )
                )

    if not issues:
        findings.append(
            Finding(
                gate=gate_name,
                severity="PASS",
                message=(
                    f"No solid interference > {volume_threshold} mm^3 "
                    f"(broad_skipped={broad_skipped}, narrow_checked={narrow_checked})."
                ),
            )
        )

    return GateResult(
        name=gate_name,
        passed=(len(issues) == 0),
        findings=findings,
        metadata={
            "broad_phase_skipped": broad_skipped,
            "narrow_phase_checked": narrow_checked,
            "issues": [asdict(iss) for iss in issues],
        },
    )


def _skew_axis_distance(
    p1: tuple[float, float, float],
    d1: tuple[float, float, float],
    p2: tuple[float, float, float],
    d2: tuple[float, float, float],
) -> float:
    n_vec = _cross(d1, d2)
    n_len = _norm(n_vec)
    if n_len < 1e-6:
        return _cross_norm(_sub(p1, p2), d1)
    return abs(_dot(_sub(p1, p2), n_vec)) / n_len


def _point_to_segment_2d(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    vx, vy = b[0] - a[0], b[1] - a[1]
    wx, wy = p[0] - a[0], p[1] - a[1]
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq < 1e-9:
        return math.hypot(wx, wy)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len_sq))
    proj_x = a[0] + t * vx
    proj_y = a[1] + t * vy
    return math.hypot(p[0] - proj_x, p[1] - proj_y)


def check_dfm_gate(
    bundle: DesignBundle,
    bores_by_part: dict[str, list[DetectedBore]],
    slots_by_part: dict[str, list[DetectedSlot]] | None = None,
) -> GateResult:
    """Run v0.2.1 Manufacturing & Process DFM checks (CNC & Sheet Metal)."""
    gate_name = "Gate 4: Process & Sheet Metal DFM"
    findings: list[Finding] = []
    metrics: dict[str, Any] = {"process": bundle.process, "parts": {}}

    if bundle.process == "cnc":
        for part_name, shape in bundle.parts.items():
            bb = shape.bounding_box()
            bbox_vol = float(bb.size.X) * float(bb.size.Y) * float(bb.size.Z)
            part_vol = float(shape.volume)
            removal_ratio = (
                max(0.0, 1.0 - (part_vol / bbox_vol)) if bbox_vol > 1e-6 else 0.0
            )
            metrics["parts"][part_name] = {
                "part_volume_mm3": round(part_vol, 2),
                "bbox_volume_mm3": round(bbox_vol, 2),
                "material_removal_ratio": round(removal_ratio, 4),
            }
            if removal_ratio > CNC_HIGH_REMOVAL_RATIO:
                findings.append(
                    Finding(
                        gate=gate_name,
                        severity="WARNING",
                        message=(
                            f"High CNC material removal ratio on '{part_name}': "
                            f"{removal_ratio * 100:.1f}% > 75% of billet volume removed. "
                            "Consider process='sheet_metal' or laser-cut + weldment to cut cost."
                        ),
                        details={
                            "code": "CNC_HIGH_MATERIAL_REMOVAL",
                            "part": part_name,
                            "removal_ratio": round(removal_ratio, 4),
                        },
                    )
                )

    elif bundle.process == "sheet_metal":
        mat_lower = bundle.material.lower()
        if "6061" in mat_lower or "7075" in mat_lower:
            findings.append(
                Finding(
                    gate=gate_name,
                    severity="WARNING",
                    message=(
                        f"Material '{bundle.material}' is brittle for sheet-metal bending "
                        "(prone to cracking). Prefer Aluminum 5052-H32, SUS304, or SPCC."
                    ),
                    details={
                        "code": "SHEET_METAL_BRITTLE_MATERIAL",
                        "material": bundle.material,
                    },
                )
            )

        for part_name, shape in bundle.parts.items():
            sm_info = bundle.sheet_metal.get(part_name)
            t = (
                sm_info.thickness
                if sm_info is not None
                else bundle.part_thickness.get(part_name)
            )
            part_bores = bores_by_part.get(part_name, [])
            part_slots = (
                slots_by_part.get(part_name, [])
                if slots_by_part is not None
                else extract_obround_slots(shape, part_name=part_name)
            )
            bends = extract_concave_bends(shape, part_name=part_name)

            # Filter B-Rep bends to true sheet-metal bends (longer than thickness)
            if t is not None:
                sheet_bends = [b for b in bends if b.axial_span_mm > t * 1.05]
            else:
                sheet_bends = bends

            metrics["parts"][part_name] = {
                "thickness_mm": t,
                "brep_bends_count": len(sheet_bends),
                "declared_bends_count": len(sm_info.bends) if sm_info else 0,
            }

            if t is not None and t >= 6.0:
                findings.append(
                    Finding(
                        gate=gate_name,
                        severity="WARNING",
                        message=(
                            f"Thick sheet-metal plate on '{part_name}' (t={t:.2f} mm >= 6.0 mm): "
                            "consider laser-cut two-piece + weld instead of heavy press-brake bending."
                        ),
                        details={
                            "code": "SHEET_METAL_THICK_PLATE",
                            "part": part_name,
                            "thickness_mm": t,
                        },
                    )
                )

            # Check declared bend specs + detected B-Rep bends
            checked_bend_radii: list[float] = []
            if sm_info is not None and t is not None:
                for idx, bend in enumerate(sm_info.bends):
                    checked_bend_radii.append(bend.inner_radius)
                    if bend.inner_radius < t - 1e-4:
                        findings.append(
                            Finding(
                                gate=gate_name,
                                severity="WARNING",
                                message=(
                                    f"Sheet-metal bend #{idx + 1} on '{part_name}' has tight "
                                    f"inner radius R={bend.inner_radius:.2f} mm < 1.0*t ({t:.2f} mm)."
                                ),
                                details={
                                    "code": "SHEET_METAL_TIGHT_BEND_RADIUS",
                                    "part": part_name,
                                    "inner_radius_mm": bend.inner_radius,
                                    "thickness_mm": t,
                                },
                            )
                        )
                    if not sheet_bends and bend.bend_line_start and bend.bend_line_end:
                        min_req = 2.0 * t + bend.inner_radius
                        for bore in part_bores:
                            if abs(bore.axis_dir[2]) < 0.95:
                                continue
                            center_2d = (bore.axis_point[0], bore.axis_point[1])
                            edge_dist = (
                                _point_to_segment_2d(
                                    center_2d,
                                    bend.bend_line_start,
                                    bend.bend_line_end,
                                )
                                - 0.5 * bore.diameter
                            )
                            if edge_dist < min_req - 1e-2:
                                findings.append(
                                    Finding(
                                        gate=gate_name,
                                        severity="WARNING",
                                        message=(
                                            f"Hole Ø{bore.diameter:.2f} mm on '{part_name}' is too "
                                            f"close to bend line ({edge_dist:.2f} mm < 2*t + R = "
                                            f"{min_req:.2f} mm); hole may distort during bending."
                                        ),
                                        details={
                                            "code": "SHEET_METAL_HOLE_NEAR_BEND",
                                            "part": part_name,
                                            "edge_to_bend_mm": round(edge_dist, 3),
                                            "required_mm": round(min_req, 3),
                                        },
                                    )
                                )

            if t is not None:
                for bend in sheet_bends:
                    if bend.inner_radius < t - 1e-4 and not any(
                        abs(bend.inner_radius - r) < 1e-3 for r in checked_bend_radii
                    ):
                        findings.append(
                            Finding(
                                gate=gate_name,
                                severity="WARNING",
                                message=(
                                    f"B-Rep bend on '{part_name}' at {bend.axis_point} has tight "
                                    f"inner radius R={bend.inner_radius:.2f} mm < 1.0*t ({t:.2f} mm)."
                                ),
                                details={
                                    "code": "SHEET_METAL_TIGHT_BEND_RADIUS",
                                    "part": part_name,
                                    "inner_radius_mm": bend.inner_radius,
                                    "thickness_mm": t,
                                },
                            )
                        )

                    min_req = 2.0 * t + bend.inner_radius
                    for bore in part_bores:
                        # Skip bores parallel to the bend axis
                        if abs(_dot(bore.axis_dir, bend.axis_dir)) > 0.95:
                            continue
                        dist_line = _skew_axis_distance(
                            bore.axis_point,
                            bore.axis_dir,
                            bend.axis_point,
                            bend.axis_dir,
                        )
                        edge_dist = dist_line - 0.5 * bore.diameter
                        if edge_dist < min_req - 1e-2:
                            findings.append(
                                Finding(
                                    gate=gate_name,
                                    severity="WARNING",
                                    message=(
                                        f"Hole Ø{bore.diameter:.2f} mm on '{part_name}' at "
                                        f"{bore.axis_point} is too close to bend ({edge_dist:.2f} mm "
                                        f"< 2*t + R = {min_req:.2f} mm); risk of hole deformation."
                                    ),
                                    details={
                                        "code": "SHEET_METAL_HOLE_NEAR_BEND",
                                        "part": part_name,
                                        "axis_point": bore.axis_point,
                                        "edge_to_bend_mm": round(edge_dist, 3),
                                        "required_mm": round(min_req, 3),
                                    },
                                )
                            )

                    for slot in part_slots:
                        if abs(_dot(slot.axis_dir, bend.axis_dir)) > 0.95:
                            continue
                        half_e = 0.5 * slot.elongation_mm
                        end_a = (
                            slot.center[0] - half_e * slot.slot_dir[0],
                            slot.center[1] - half_e * slot.slot_dir[1],
                            slot.center[2] - half_e * slot.slot_dir[2],
                        )
                        end_b = (
                            slot.center[0] + half_e * slot.slot_dir[0],
                            slot.center[1] + half_e * slot.slot_dir[1],
                            slot.center[2] + half_e * slot.slot_dir[2],
                        )
                        dist_line = min(
                            _skew_axis_distance(
                                end_a, slot.axis_dir, bend.axis_point, bend.axis_dir
                            ),
                            _skew_axis_distance(
                                end_b, slot.axis_dir, bend.axis_point, bend.axis_dir
                            ),
                        )
                        edge_dist = dist_line - 0.5 * slot.width
                        if edge_dist < min_req - 1e-2:
                            findings.append(
                                Finding(
                                    gate=gate_name,
                                    severity="WARNING",
                                    message=(
                                        f"Slot {slot.width:.2f}x{slot.slot_length:.2f} mm on "
                                        f"'{part_name}' at {slot.center} is too close to bend "
                                        f"({edge_dist:.2f} mm < 2*t + R = {min_req:.2f} mm); "
                                        "risk of slot deformation."
                                    ),
                                    details={
                                        "code": "SHEET_METAL_HOLE_NEAR_BEND",
                                        "part": part_name,
                                        "feature": "slot",
                                        "center": slot.center,
                                        "edge_to_bend_mm": round(edge_dist, 3),
                                        "required_mm": round(min_req, 3),
                                    },
                                )
                            )

    if not findings:
        findings.append(
            Finding(
                gate=gate_name,
                severity="PASS",
                message=f"All parts pass {bundle.process} DFM sanity checks.",
            )
        )

    return GateResult(
        name=gate_name,
        passed=True,  # DFM checks are advisory warnings unless escalated later
        findings=findings,
        metadata=metrics,
    )


def run_verification(
    spec: CadSpec,
    build_result: BuildResult,
    strict: bool = False,
) -> VerificationReport:
    """Execute v0.1 Gate 1 and Gate 2 and return a VerificationReport."""
    gate1 = check_standards_gate(spec, build_result=build_result, strict=strict)
    gate2 = check_interference_gate(build_result.placed_parts)
    return VerificationReport(
        project=spec.project,
        passed=(gate1.passed and gate2.passed),
        strict=strict,
        gate1_standards=gate1,
        gate2_interference=gate2,
    )


def run_bundle_verification(
    bundle: DesignBundle,
    strict: bool = False,
) -> VerificationReport:
    """Execute Gate 1, Gate 2, optional Gate 3 (scan), and Gate 4 (DFM) on a DesignBundle."""
    if bundle.source_spec is not None:
        placed = bundle.to_placed_parts()
        pseudo_build = BuildResult(
            spec=bundle.source_spec,
            parts=dict(bundle.parts),
            placed_parts=placed,
            assembly=bundle.to_compound(),
        )
        gate1 = check_standards_gate(
            bundle.source_spec, build_result=pseudo_build, strict=strict
        )
        bores_by_part = {
            p.name: extract_cylindrical_bores(p.solid, part_name=p.name)
            for p in placed
        }
    else:
        gate1, bores_by_part = check_standards_gate_for_bundle(bundle, strict=strict)

    gate2 = check_interference_gate(bundle.to_placed_parts())

    gate3: GateResult | None = None
    if bundle.scan_path is not None:
        from headless_cad.scan_verify import check_scan_clearance_gate

        gate3 = check_scan_clearance_gate(
            parts=bundle.parts,
            scan_path=bundle.scan_path,
            min_clearance_mm=bundle.min_scan_clearance_mm,
            contact_zones=bundle.contact_zones,
            strict=strict,
            scan_rotation_deg=bundle.scan_rotation_deg,
            scan_translation=bundle.scan_translation,
        )

    slots_by_part: dict[str, list[DetectedSlot]] = {name: [] for name in bundle.parts}
    for s_dict in gate1.metadata.get("detected_slots", []):
        p_name = s_dict.get("part_name")
        if p_name in slots_by_part:
            slots_by_part[p_name].append(
                DetectedSlot(
                    part_name=p_name,
                    width=float(s_dict["width"]),
                    slot_length=float(s_dict["slot_length"]),
                    elongation_mm=float(s_dict["elongation_mm"]),
                    center=tuple(s_dict["center"]),
                    axis_dir=tuple(s_dict["axis_dir"]),
                    slot_dir=tuple(s_dict["slot_dir"]),
                    axial_span_mm=float(s_dict["axial_span_mm"]),
                )
            )

    gate4 = check_dfm_gate(bundle, bores_by_part, slots_by_part=slots_by_part)

    all_passed = (
        gate1.passed
        and gate2.passed
        and (gate3.passed if gate3 is not None else True)
        and gate4.passed
    )
    return VerificationReport(
        project=bundle.project,
        passed=all_passed,
        strict=strict,
        gate1_standards=gate1,
        gate2_interference=gate2,
        gate3_scan=gate3,
        gate4_dfm=gate4,
    )
