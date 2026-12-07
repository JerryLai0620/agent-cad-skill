"""v0.2 Python-first DesignBundle contract and SolidWorks-friendly 3D export helpers."""

from __future__ import annotations

import importlib.util
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from build123d import Align, Box, Compound, Cylinder, Part, Pos, Rot, Solid, export_step, export_stl

from headless_cad.builder import BuildResult, PlacedPart
from headless_cad.schema import AssemblyItem, CadSpec, HoleSpec, PartDimensions, PartSpec

ProcessType = Literal["cnc", "sheet_metal", "fdm_3dp"]

_BORE_STR_RE = re.compile(
    r"^\s*[Øø]?\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*(.*)\s*$"
)


@dataclass
class ContactZone:
    """Spherical zone where a design part intentionally mates with a 3D scan surface."""

    name: str
    center: tuple[float, float, float]
    radius: float


@dataclass
class FunctionalBoreSpec:
    """Explicitly exempted non-standard functional bore (e.g. bearing seat '22.0 H7')."""

    diameter: float
    tolerance: str | None = None
    label: str | None = None

    def format_callout(self) -> str:
        tol_str = f" {self.tolerance}" if self.tolerance else ""
        return f"Ø{self.diameter:.2f}{tol_str} (functional)"


def parse_functional_bore(
    entry: float | int | str | FunctionalBoreSpec,
) -> FunctionalBoreSpec:
    """Parse a functional_bores entry (float, '22.0 H7', or FunctionalBoreSpec)."""
    if isinstance(entry, FunctionalBoreSpec):
        return entry
    if isinstance(entry, (int, float)):
        return FunctionalBoreSpec(diameter=float(entry))
    if isinstance(entry, str):
        match = _BORE_STR_RE.match(entry)
        if not match:
            raise ValueError(f"Cannot parse functional_bore entry: {entry!r}")
        dia = float(match.group(1))
        rest = match.group(2).strip() or None
        return FunctionalBoreSpec(diameter=dia, tolerance=rest)
    raise TypeError(f"Unsupported functional_bore entry type: {type(entry).__name__}")


@dataclass
class BendSpec:
    """Metadata for a single sheet-metal bend line (for DFM and flat-pattern export)."""

    angle_deg: float
    inner_radius: float
    k_factor: float = 0.4
    flange_lengths: tuple[float, float] | None = None
    bend_line_start: tuple[float, float] | None = None
    bend_line_end: tuple[float, float] | None = None


@dataclass
class FlatCircleCutout:
    """Circular hole cutout in 1:1 sheet-metal flat-pattern coordinates (mm)."""

    center: tuple[float, float]
    diameter: float


@dataclass
class FlatSlotCutout:
    """Obround (stadium) slot cutout in 1:1 sheet-metal flat-pattern coordinates (mm)."""

    center: tuple[float, float]
    width: float
    elongation: float
    angle_deg: float = 0.0


@dataclass
class SheetMetalInfo:
    """Sheet-metal fabrication metadata for a single part."""

    thickness: float
    bends: list[BendSpec] = field(default_factory=list)
    width: float | None = None
    flat_outline: list[tuple[float, float]] | None = None
    flat_circles: list[FlatCircleCutout] = field(default_factory=list)
    flat_slots: list[FlatSlotCutout] = field(default_factory=list)


@dataclass
class DesignBundle:
    """Standard v0.2 design output contract returned by design.py scripts."""

    project: str
    parts: dict[str, Part | Solid]
    revision: str = "0.2"
    units: Literal["mm"] = "mm"
    material: str = "Aluminum 6061-T6"
    process: ProcessType = "cnc"
    general_tolerance: str = "ISO 2768-m"
    functional_bores: dict[str, list[float | str | FunctionalBoreSpec]] = field(
        default_factory=dict
    )
    scan_path: str | Path | None = None
    min_scan_clearance_mm: float = 3.0
    contact_zones: list[ContactZone] = field(default_factory=list)
    scan_rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)
    scan_translation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    surface_finish: str = "As Machined"
    edge_break: str = "Break all sharp edges C0.5 / Deburr"
    quantity: int = 1
    sheet_metal: dict[str, SheetMetalInfo] = field(default_factory=dict)
    part_thickness: dict[str, float] = field(default_factory=dict)
    hole_annotations: dict[str, list[HoleSpec]] = field(default_factory=dict)
    part_metadata: dict[str, dict[str, Any]] = field(default_factory=dict)
    allow_multi_solid_parts: set[str] = field(default_factory=set)
    clearance_oversize_pct: float | None = None
    source_spec: CadSpec | None = None

    def __post_init__(self) -> None:
        if not self.project or not self.project.strip():
            raise ValueError("DesignBundle.project must be a non-empty string")
        if not self.parts:
            raise ValueError("DesignBundle.parts must contain at least one part")
        if self.quantity < 1:
            raise ValueError("DesignBundle.quantity must be >= 1")
        if self.min_scan_clearance_mm <= 0.0:
            raise ValueError("DesignBundle.min_scan_clearance_mm must be > 0")

    def parsed_functional_bores(self, part_name: str) -> list[FunctionalBoreSpec]:
        """Return parsed FunctionalBoreSpec items declared for a given part."""
        entries = self.functional_bores.get(part_name, [])
        return [parse_functional_bore(e) for e in entries]

    def to_compound(self) -> Compound:
        """Wrap all parts into a labeled assembly Compound."""
        children: list[Part | Solid] = []
        for name, shape in self.parts.items():
            shape.label = name
            children.append(shape)
        return Compound(label=self.project, children=children)

    def to_placed_parts(self) -> list[PlacedPart]:
        """Convert parts mapping into PlacedPart entries for Gate 2 & drawing helpers."""
        placed: list[PlacedPart] = []
        for name, shape in self.parts.items():
            bb = shape.bounding_box()
            dims = PartDimensions(
                width=max(float(bb.size.X), 1e-3),
                depth=max(float(bb.size.Y), 1e-3),
                height=max(float(bb.size.Z), 1e-3),
                thickness=self.part_thickness.get(name),
            )
            dummy_spec = PartSpec(
                name=name,
                type="block",
                dimensions=dims,
                holes=self.hole_annotations.get(name, []),
            )
            placed.append(
                PlacedPart(
                    name=name,
                    part_name=name,
                    spec=dummy_spec,
                    assembly_item=AssemblyItem(part=name),
                    solid=shape,
                )
            )
        return placed


def load_design_module(path: str | Path) -> DesignBundle:
    """Dynamically load a design.py module and obtain its DesignBundle."""
    script_path = Path(path).resolve()
    if not script_path.exists():
        raise FileNotFoundError(f"Design script not found: {script_path}")

    module_name = f"_headless_cad_design_{script_path.stem}_{abs(hash(script_path))}"
    spec = importlib.util.spec_from_file_location(module_name, str(script_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to import design script: {script_path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    script_dir = str(script_path.parent)
    added_sys_path = False
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
        added_sys_path = True
    try:
        spec.loader.exec_module(module)
    finally:
        if added_sys_path and script_dir in sys.path:
            sys.path.remove(script_dir)

    bundle: Any = None
    if hasattr(module, "build") and callable(module.build):
        bundle = module.build()
    elif hasattr(module, "DESIGN"):
        bundle = module.DESIGN
    else:
        raise AttributeError(
            f"Design script {script_path.name} must define a callable 'build() -> DesignBundle' or 'DESIGN' variable."
        )

    if not isinstance(bundle, DesignBundle):
        raise TypeError(
            f"Design script {script_path.name} returned {type(bundle).__name__}, expected DesignBundle."
        )

    if bundle.scan_path is not None:
        sp = Path(bundle.scan_path)
        if not sp.is_absolute():
            candidate = script_path.parent / sp
            if candidate.exists():
                bundle.scan_path = candidate
    return bundle


def bundle_from_spec(spec: CadSpec, build_result: BuildResult) -> DesignBundle:
    """Convert a v0.1 CadSpec + BuildResult into a v0.2 DesignBundle."""
    parts: dict[str, Part | Solid] = {}
    functional_bores: dict[str, list[float | str | FunctionalBoreSpec]] = {}
    part_thickness: dict[str, float] = {}
    hole_annotations: dict[str, list[HoleSpec]] = {}
    part_metadata: dict[str, dict[str, Any]] = {}

    for placed in build_result.placed_parts:
        parts[placed.name] = placed.solid
        hole_annotations[placed.name] = list(placed.spec.holes)
        t = (
            placed.spec.dimensions.thickness
            if placed.spec.dimensions.thickness is not None
            else placed.spec.dimensions.height
        )
        part_thickness[placed.name] = t
        part_metadata[placed.name] = {
            "position": placed.assembly_item.position,
            "rotation": placed.assembly_item.rotation,
            "dimensions": {
                "width": placed.spec.dimensions.width,
                "depth": placed.spec.dimensions.depth,
                "height": placed.spec.dimensions.height,
                "thickness": placed.spec.dimensions.thickness,
            },
        }
        funcs = [
            FunctionalBoreSpec(diameter=h.resolved_diameter(), label=h.id)
            for h in placed.spec.holes
            if h.functional_bore
        ]
        if funcs:
            functional_bores[placed.name] = funcs

    return DesignBundle(
        project=spec.project,
        parts=parts,
        revision=spec.revision,
        units=spec.units,
        material=spec.material,
        process=spec.process,
        general_tolerance=spec.general_tolerance,
        functional_bores=functional_bores,
        surface_finish=spec.surface_finish,
        edge_break=spec.edge_break,
        quantity=spec.quantity,
        part_thickness=part_thickness,
        hole_annotations=hole_annotations,
        part_metadata=part_metadata,
        clearance_oversize_pct=spec.clearance_oversize_pct,
        source_spec=spec,
    )


def make_obround_slot(
    width: float,
    elongation: float,
    height: float,
    angle_deg: float = 0.0,
) -> Part:
    """Create a 3D obround (stadium) slot cutter aligned along local Z in [0, height].

    `width` is the slot width (diameter of both semicircular ends).
    `elongation` is the center-to-center distance between the two end circles
    (total slot length = width + elongation).
    """
    if width <= 0.0 or elongation <= 0.0 or height <= 0.0:
        raise ValueError("width, elongation, and height must all be > 0")
    radius = 0.5 * width
    c1 = Cylinder(
        radius=radius,
        height=height,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(-0.5 * elongation, 0.0, 0.0))
    c2 = Cylinder(
        radius=radius,
        height=height,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).moved(Pos(0.5 * elongation, 0.0, 0.0))
    mid = Box(
        elongation,
        width,
        height,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    )
    slot = Part((c1 + c2 + mid).solids())
    if abs(angle_deg) > 1e-6:
        slot = slot.moved(Rot(0.0, 0.0, angle_deg))
    return slot


def make_step_lip_rabbet(
    cav_x0: float,
    cav_x1: float,
    cav_y0: float,
    cav_y1: float,
    split_z: float,
    lip_width: float = 1.2,
    lip_height: float = 1.5,
    clearance: float = 0.12,
) -> tuple[Part, Part]:
    """Build matching male step lip (for bottom_shell) and female rabbet cutter (for top_lid).

    Returns `(male_lip, female_rabbet_cutter)`:
    - `male_lip` rises from `split_z - 0.5` (embedded in bottom_shell) to `split_z + lip_height`
      with radial width `lip_width - clearance` around the inner cavity perimeter.
    - `female_rabbet_cutter` cuts `top_lid` from `split_z - 0.5` to `split_z + lip_height + clearance`
      with radial width `lip_width`, leaving a clean `clearance` gap on both radial and top faces.
    """
    if lip_width <= clearance or lip_height <= 0.0:
        raise ValueError("lip_width must be > clearance and lip_height must be > 0")

    male_w = lip_width - clearance
    male_outer = Box(
        (cav_x1 - cav_x0) + 2.0 * male_w,
        (cav_y1 - cav_y0) + 2.0 * male_w,
        lip_height + 0.5,
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(cav_x0 - male_w, cav_y0 - male_w, split_z - 0.5))
    male_inner = Box(
        cav_x1 - cav_x0,
        cav_y1 - cav_y0,
        lip_height + 1.5,
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(cav_x0, cav_y0, split_z - 1.0))
    male_lip = Part((male_outer - male_inner).solids())

    female_rabbet_cutter = Box(
        (cav_x1 - cav_x0) + 2.0 * lip_width,
        (cav_y1 - cav_y0) + 2.0 * lip_width,
        lip_height + clearance + 0.5,
        align=(Align.MIN, Align.MIN, Align.MIN),
    ).moved(Pos(cav_x0 - lip_width, cav_y0 - lip_width, split_z - 0.5))
    return male_lip, female_rabbet_cutter


def export_bundle_3d(bundle: DesignBundle, out_dir: str | Path) -> dict[str, Any]:
    """Export total assembly STEP/STL plus individual per-part STEP/STL under parts/."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    parts_dir = out / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    assembly = bundle.to_compound()
    asm_step = out / f"{bundle.project}.step"
    asm_stl = out / f"{bundle.project}.stl"
    export_step(assembly, str(asm_step))
    export_stl(assembly, str(asm_stl))

    part_files: dict[str, dict[str, Path]] = {}
    for name, shape in bundle.parts.items():
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)
        p_step = parts_dir / f"{safe_name}.step"
        p_stl = parts_dir / f"{safe_name}.stl"
        export_step(shape, str(p_step))
        export_stl(shape, str(p_stl))
        part_files[name] = {"step": p_step, "stl": p_stl}

    return {
        "assembly_step": asm_step,
        "assembly_stl": asm_stl,
        "parts": part_files,
    }
