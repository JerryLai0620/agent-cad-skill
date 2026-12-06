"""Parametric 3D CAD modeling and assembly export via build123d (OCCT)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from build123d import (
    Align,
    Box,
    Compound,
    Cylinder,
    GeomType,
    Part,
    Pos,
    Rot,
    Solid,
    export_step,
    export_stl,
    fillet,
)

from headless_cad.schema import AssemblyItem, CadSpec, HoleSpec, PartDimensions, PartSpec

_HOLE_OVERCUT_MM = 1.0


@dataclass
class PlacedPart:
    """A single part instance positioned in global assembly coordinates."""

    name: str
    part_name: str
    spec: PartSpec
    assembly_item: AssemblyItem
    solid: Part | Solid


@dataclass
class BuildResult:
    """Complete 3D build output for a CadSpec."""

    spec: CadSpec
    parts: dict[str, Part]
    placed_parts: list[PlacedPart]
    assembly: Compound


def _make_hole_cylinder(
    hole: HoleSpec, dims: PartDimensions, part_type: str
) -> Part:
    """Create a cutting cylinder for a hole specification in part-local coordinates."""
    radius = hole.resolved_diameter() / 2.0
    ov = _HOLE_OVERCUT_MM

    if hole.face == "bottom":
        through_span = dims.thickness if part_type == "l_bracket" else dims.height
        assert through_span is not None
        length = (hole.depth if hole.depth is not None else through_span + ov) + ov
        transform = Pos(float(hole.x), float(hole.y), -ov)

    elif hole.face == "top":
        if part_type == "l_bracket":
            assert dims.thickness is not None
            top_z = dims.height if float(hole.y) <= dims.thickness else dims.thickness
        else:
            top_z = dims.height
        length = (hole.depth if hole.depth is not None else top_z + ov) + ov
        transform = Pos(float(hole.x), float(hole.y), top_z + ov) * Rot(180.0, 0.0, 0.0)

    elif hole.face in ("vertical", "front"):
        through_span = dims.thickness if part_type == "l_bracket" else dims.depth
        assert through_span is not None
        length = (hole.depth if hole.depth is not None else through_span + ov) + ov
        transform = Pos(float(hole.x), -ov, float(hole.z)) * Rot(-90.0, 0.0, 0.0)

    elif hole.face == "back":
        back_y = dims.thickness if part_type == "l_bracket" else dims.depth
        assert back_y is not None
        length = (hole.depth if hole.depth is not None else back_y + ov) + ov
        transform = Pos(float(hole.x), back_y + ov, float(hole.z)) * Rot(90.0, 0.0, 0.0)

    elif hole.face == "left":
        length = (hole.depth if hole.depth is not None else dims.width + ov) + ov
        transform = Pos(-ov, float(hole.y), float(hole.z)) * Rot(0.0, 90.0, 0.0)

    elif hole.face == "right":
        length = (hole.depth if hole.depth is not None else dims.width + ov) + ov
        transform = Pos(dims.width + ov, float(hole.y), float(hole.z)) * Rot(
            0.0, -90.0, 0.0
        )

    else:
        raise ValueError(f"Unsupported hole face: {hole.face!r}")

    if hole.slot_length is not None:
        from headless_cad.design_api import make_obround_slot

        d = hole.resolved_diameter()
        cutter = make_obround_slot(
            width=d,
            elongation=hole.slot_length - d,
            height=length,
            angle_deg=hole.slot_angle_deg,
        )
        return cutter.moved(transform)

    cyl = Cylinder(
        radius=radius,
        height=length,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    )
    return cyl.moved(transform)


def _apply_holes(solid: Part, part_spec: PartSpec) -> Part:
    """Subtract all declared holes from a solid part."""
    result = solid
    for hole in part_spec.holes:
        cutter = _make_hole_cylinder(hole, part_spec.dimensions, part_spec.type)
        result = result - cutter
    return Part(result.solids(), label=part_spec.name)


def _build_block(part_spec: PartSpec) -> Part:
    """Build a rectangular block part in the positive octant [0, W] x [0, D] x [0, H]."""
    d = part_spec.dimensions
    block = Box(
        d.width,
        d.depth,
        d.height,
        align=(Align.MIN, Align.MIN, Align.MIN),
    )
    return _apply_holes(block, part_spec)


def _build_l_bracket(part_spec: PartSpec) -> Part:
    """Build an L-bracket in the positive octant with optional inner-corner fillet."""
    d = part_spec.dimensions
    assert d.thickness is not None
    t = d.thickness

    horiz = Box(d.width, d.depth, t, align=(Align.MIN, Align.MIN, Align.MIN))
    vert = Box(d.width, t, d.height, align=(Align.MIN, Align.MIN, Align.MIN))
    bracket = Part((horiz + vert).solids(), label=part_spec.name)

    if d.fillet_radius > 0.0:
        inner_edges = [
            edge
            for edge in bracket.edges()
            if edge.geom_type == GeomType.LINE
            and abs(abs(edge.tangent_at(0.5).X) - 1.0) < 1e-4
            and abs(edge.position_at(0.5).Y - t) < 1e-3
            and abs(edge.position_at(0.5).Z - t) < 1e-3
        ]
        if not inner_edges:
            raise RuntimeError(
                f"Could not locate inner corner edge on l_bracket {part_spec.name!r} at Y={t}, Z={t}"
            )
        bracket = Part(fillet(inner_edges, d.fillet_radius).solids(), label=part_spec.name)

    return _apply_holes(bracket, part_spec)


def build_part(part_spec: PartSpec) -> Part:
    """Build a single Part from its PartSpec."""
    if part_spec.type == "block":
        return _build_block(part_spec)
    if part_spec.type == "l_bracket":
        return _build_l_bracket(part_spec)
    raise ValueError(f"Unsupported part type: {part_spec.type!r}")


def build_assembly(spec: CadSpec) -> BuildResult:
    """Build all parts and position them into a global assembly Compound."""
    parts: dict[str, Part] = {
        part_spec.name: build_part(part_spec) for part_spec in spec.parts
    }

    part_counts: dict[str, int] = {}
    for item in spec.assembly:
        part_counts[item.part] = part_counts.get(item.part, 0) + 1

    seen_counts: dict[str, int] = {}
    placed_parts: list[PlacedPart] = []

    for item in spec.assembly:
        part_spec = spec.get_part(item.part)
        base_solid = parts[item.part]
        loc = Pos(*item.position) * Rot(*item.rotation)
        moved = base_solid.moved(loc)

        if part_counts[item.part] == 1:
            inst_name = item.part
        else:
            idx = seen_counts.get(item.part, 0) + 1
            seen_counts[item.part] = idx
            inst_name = f"{item.part}_{idx}"

        moved.label = inst_name
        placed_parts.append(
            PlacedPart(
                name=inst_name,
                part_name=item.part,
                spec=part_spec,
                assembly_item=item,
                solid=moved,
            )
        )

    assembly = Compound(
        label=spec.project,
        children=[p.solid for p in placed_parts],
    )
    return BuildResult(
        spec=spec,
        parts=parts,
        placed_parts=placed_parts,
        assembly=assembly,
    )


def export_step_file(build_result: BuildResult, path: str | Path) -> Path:
    """Export the built assembly to a STEP (.step) file."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_step(build_result.assembly, str(out_path))
    return out_path


def export_stl_file(build_result: BuildResult, path: str | Path) -> Path:
    """Export the built assembly to an STL (.stl) mesh file."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_stl(build_result.assembly, str(out_path))
    return out_path
