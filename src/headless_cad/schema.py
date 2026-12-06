"""Pydantic v2 schema for validating headless-cad spec.yaml files."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from headless_cad.standards import get_hole_diameter

FaceName = Literal["bottom", "top", "vertical", "front", "back", "left", "right"]
HoleKind = Literal["clearance", "tapped", "custom"]
ClearanceFit = Literal["fine", "medium", "coarse"]
PartType = Literal["l_bracket", "block"]
ProcessType = Literal["cnc", "sheet_metal", "fdm_3dp"]


class HoleSpec(BaseModel):
    """Definition of a single hole feature on a part face."""

    id: str = Field(min_length=1)
    face: FaceName
    x: float | None = None
    y: float | None = None
    z: float | None = None
    kind: HoleKind = "clearance"
    thread: str | None = None
    fit: ClearanceFit = "medium"
    diameter: float | None = Field(default=None, gt=0.0)
    functional_bore: bool = False
    depth: float | None = Field(default=None, gt=0.0)
    slot_length: float | None = Field(default=None, gt=0.0)
    slot_angle_deg: float = 0.0

    @model_validator(mode="after")
    def _validate_coordinates_and_sizing(self) -> HoleSpec:
        if self.face in ("bottom", "top"):
            if self.x is None or self.y is None:
                raise ValueError(
                    f"Hole {self.id!r} on face {self.face!r} requires both 'x' and 'y'"
                )
        elif self.face in ("vertical", "front", "back"):
            if self.x is None or self.z is None:
                raise ValueError(
                    f"Hole {self.id!r} on face {self.face!r} requires both 'x' and 'z'"
                )
        elif self.face in ("left", "right"):
            if self.y is None or self.z is None:
                raise ValueError(
                    f"Hole {self.id!r} on face {self.face!r} requires both 'y' and 'z'"
                )

        if self.kind in ("clearance", "tapped"):
            if self.thread is None and self.diameter is None:
                raise ValueError(
                    f"Hole {self.id!r} with kind={self.kind!r} requires 'thread' or explicit 'diameter'"
                )
        elif self.kind == "custom":
            if self.diameter is None:
                raise ValueError(
                    f"Hole {self.id!r} with kind='custom' requires explicit 'diameter'"
                )
        if self.slot_length is not None:
            d = self.resolved_diameter()
            if self.slot_length <= d:
                raise ValueError(
                    f"Hole {self.id!r}: slot_length ({self.slot_length}) must be > diameter ({d})"
                )
        return self

    def resolved_diameter(self) -> float:
        """Return hole diameter in mm (explicit diameter takes precedence over thread table)."""
        if self.diameter is not None:
            return float(self.diameter)
        assert self.thread is not None
        assert self.kind in ("clearance", "tapped")
        return get_hole_diameter(self.thread, self.kind, self.fit)


class PartDimensions(BaseModel):
    """Parametric bounding dimensions of a part in mm."""

    width: float = Field(gt=0.0)
    depth: float = Field(gt=0.0)
    height: float = Field(gt=0.0)
    thickness: float | None = Field(default=None, gt=0.0)
    fillet_radius: float = Field(default=0.0, ge=0.0)


class PartSpec(BaseModel):
    """Single manufactured component specification."""

    name: str = Field(min_length=1)
    type: PartType
    dimensions: PartDimensions
    holes: list[HoleSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_part_geometry(self) -> PartSpec:
        if self.type == "l_bracket":
            t = self.dimensions.thickness
            if t is None:
                raise ValueError(
                    f"Part {self.name!r} of type 'l_bracket' requires 'dimensions.thickness'"
                )
            if t >= min(self.dimensions.depth, self.dimensions.height):
                raise ValueError(
                    f"Part {self.name!r}: thickness ({t}) must be smaller than depth ({self.dimensions.depth}) and height ({self.dimensions.height})"
                )
            max_fillet = min(self.dimensions.depth - t, self.dimensions.height - t)
            if self.dimensions.fillet_radius >= max_fillet:
                raise ValueError(
                    f"Part {self.name!r}: fillet_radius ({self.dimensions.fillet_radius}) must be < {max_fillet}"
                )

        seen_ids: set[str] = set()
        for hole in self.holes:
            if hole.id in seen_ids:
                raise ValueError(
                    f"Duplicate hole id {hole.id!r} in part {self.name!r}"
                )
            seen_ids.add(hole.id)
        return self


class AssemblyItem(BaseModel):
    """Placement of a part instance in global assembly coordinates (mm, degrees)."""

    part: str = Field(min_length=1)
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)


class CadSpec(BaseModel):
    """Top-level specification document for a headless-cad assembly."""

    project: str = Field(min_length=1)
    revision: str = "0.1"
    units: Literal["mm"] = "mm"
    material: str = "Aluminum 6061-T6"
    process: ProcessType = "cnc"
    general_tolerance: str = "ISO 2768-m"
    surface_finish: str = "As Machined"
    edge_break: str = "Break all sharp edges C0.5 / Deburr"
    quantity: int = Field(default=1, ge=1)
    clearance_oversize_pct: float | None = Field(default=None, ge=0.0)
    parts: list[PartSpec] = Field(min_length=1)
    assembly: list[AssemblyItem] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_references(self) -> CadSpec:
        part_names: set[str] = set()
        for part in self.parts:
            if part.name in part_names:
                raise ValueError(f"Duplicate part name {part.name!r}")
            part_names.add(part.name)

        for idx, item in enumerate(self.assembly):
            if item.part not in part_names:
                raise ValueError(
                    f"Assembly item [{idx}] references unknown part {item.part!r}"
                )
        return self

    def get_part(self, name: str) -> PartSpec:
        """Look up a PartSpec by name."""
        for part in self.parts:
            if part.name == name:
                return part
        raise KeyError(f"Part {name!r} not found in spec")


def load_spec(path: str | Path) -> CadSpec:
    """Load and validate a YAML specification file into a CadSpec."""
    spec_path = Path(path)
    with spec_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"Spec file {spec_path} must deserialize to a YAML mapping")
    return CadSpec.model_validate(raw)
