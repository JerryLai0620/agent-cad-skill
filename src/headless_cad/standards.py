"""ISO 262 preferred metric threads and ISO 273 clearance / tap-drill tables."""

from __future__ import annotations

import re
from typing import Literal

ISO_262_PREFERRED_THREADS: tuple[str, ...] = (
    "M2",
    "M2.5",
    "M3",
    "M4",
    "M5",
    "M6",
    "M8",
    "M10",
    "M12",
)

# Values in millimetres per ISO 273 & standard coarse-pitch tap-drill charts
ISO_273_TABLE: dict[str, dict[str, float]] = {
    "M2": {"tap_drill": 1.6, "fine": 2.2, "medium": 2.4, "coarse": 2.6},
    "M2.5": {"tap_drill": 2.05, "fine": 2.7, "medium": 2.9, "coarse": 3.1},
    "M3": {"tap_drill": 2.5, "fine": 3.2, "medium": 3.4, "coarse": 3.6},
    "M4": {"tap_drill": 3.3, "fine": 4.3, "medium": 4.5, "coarse": 4.8},
    "M5": {"tap_drill": 4.2, "fine": 5.3, "medium": 5.5, "coarse": 5.8},
    "M6": {"tap_drill": 5.0, "fine": 6.4, "medium": 6.6, "coarse": 7.0},
    "M8": {"tap_drill": 6.8, "fine": 8.4, "medium": 9.0, "coarse": 10.0},
    "M10": {"tap_drill": 8.5, "fine": 10.5, "medium": 11.0, "coarse": 12.0},
    "M12": {"tap_drill": 10.2, "fine": 13.0, "medium": 13.5, "coarse": 14.5},
}

# Non-preferred metric threads (valid ISO sizes that should trigger warnings in default mode)
NON_PREFERRED_ISO_THREADS: dict[str, dict[str, float]] = {
    "M7": {"tap_drill": 6.0, "fine": 7.4, "medium": 7.6, "coarse": 8.0},
    "M9": {"tap_drill": 7.75, "fine": 9.5, "medium": 10.0, "coarse": 10.5},
    "M11": {"tap_drill": 9.5, "fine": 11.5, "medium": 12.0, "coarse": 13.0},
}

# ISO 4762 Socket Head Cap Screw (SHCS) nominal head diameters (mm)
ISO_4762_HEAD_DIAMETERS: dict[str, float] = {
    "M2": 3.8,
    "M2.5": 4.5,
    "M3": 5.5,
    "M4": 7.0,
    "M5": 8.5,
    "M6": 10.0,
    "M7": 11.5,
    "M8": 13.0,
    "M9": 14.5,
    "M10": 16.0,
    "M11": 17.0,
    "M12": 18.0,
}

_THREAD_RE = re.compile(r"^\s*[mM]\s*(\d+(?:\.\d+)?)\s*$")


def normalize_thread(thread: str) -> str:
    """Normalize a metric thread designation such as ' m4 ' -> 'M4'."""
    match = _THREAD_RE.match(thread)
    if not match:
        return thread.strip().upper()
    size = match.group(1)
    if "." in size:
        size = size.rstrip("0").rstrip(".")
    return f"M{size}"


def is_preferred_thread(thread: str) -> bool:
    """Return True if the thread is in the ISO 262 preferred whitelist."""
    return normalize_thread(thread) in ISO_273_TABLE


def is_non_preferred_metric_thread(thread: str) -> bool:
    """Return True if the thread is a recognized non-preferred metric size (e.g. M7, M9)."""
    return normalize_thread(thread) in NON_PREFERRED_ISO_THREADS


def get_hole_diameter(
    thread: str,
    kind: Literal["clearance", "tapped"],
    fit: Literal["fine", "medium", "coarse"] = "medium",
) -> float:
    """Resolve nominal hole diameter (mm) for a metric thread and hole kind."""
    norm = normalize_thread(thread)
    row = ISO_273_TABLE.get(norm) or NON_PREFERRED_ISO_THREADS.get(norm)
    if row is None:
        raise ValueError(f"Unsupported metric thread specification: {thread!r}")
    if kind == "tapped":
        return row["tap_drill"]
    if kind == "clearance":
        if fit not in ("fine", "medium", "coarse"):
            raise ValueError(f"Invalid clearance fit: {fit!r}")
        return row[fit]
    raise ValueError(f"Invalid hole kind for thread lookup: {kind!r}")


def all_standard_diameters() -> list[tuple[float, str]]:
    """Return all ISO 273 preferred standard diameters paired with descriptive labels."""
    entries: list[tuple[float, str]] = []
    for thread in ISO_262_PREFERRED_THREADS:
        row = ISO_273_TABLE[thread]
        entries.append((row["tap_drill"], f"{thread} tap_drill"))
        for fit in ("fine", "medium", "coarse"):
            entries.append((row[fit], f"{thread} clearance ({fit})"))
    return entries


def match_standard_diameter(diameter: float, tolerance: float = 0.05) -> list[str]:
    """Return labels of ISO 273 standard hole diameters matching within tolerance (mm)."""
    return [
        label
        for std_d, label in all_standard_diameters()
        if abs(diameter - std_d) <= tolerance
    ]


def nearest_standard_diameter(diameter: float) -> tuple[float, str]:
    """Return the closest ISO 273 standard diameter and its label."""
    entries = all_standard_diameters()
    return min(entries, key=lambda item: abs(item[0] - diameter))


def infer_clearance_thread(diameter: float, tolerance: float = 0.05) -> str | None:
    """Infer the ISO metric thread size if a bore diameter matches a clearance hole."""
    best_thread: str | None = None
    best_diff = tolerance + 1e-9
    for table in (ISO_273_TABLE, NON_PREFERRED_ISO_THREADS):
        for thread, row in table.items():
            for fit in ("fine", "medium", "coarse"):
                diff = abs(diameter - row[fit])
                if diff <= tolerance and diff < best_diff:
                    best_diff = diff
                    best_thread = thread
    return best_thread


def get_tool_access_diameter(thread: str, margin_mm: float = 2.0) -> float:
    """Return ISO 4762 socket head diameter plus wrench/tool clearance margin (mm)."""
    norm = normalize_thread(thread)
    head_d = ISO_4762_HEAD_DIAMETERS.get(norm)
    if head_d is None:
        raise ValueError(f"No ISO 4762 head diameter entry for thread {thread!r}")
    return head_d + margin_mm


def get_process_clearance_diameter(
    thread: str,
    process: str = "cnc",
    fit: Literal["fine", "medium", "coarse"] | None = None,
    clearance_oversize_pct: float = 0.0,
) -> float:
    """Resolve clearance hole diameter with process-aware fit (Coarse + optional oversize)."""
    if fit is None:
        resolved_fit: Literal["fine", "medium", "coarse"] = (
            "coarse" if process in ("fdm_3dp", "sheet_metal") else "medium"
        )
    else:
        resolved_fit = fit
    base_d = get_hole_diameter(thread, "clearance", resolved_fit)
    if process in ("fdm_3dp", "sheet_metal") and clearance_oversize_pct > 0.0:
        return round(base_d * (1.0 + clearance_oversize_pct / 100.0), 4)
    return base_d


def match_standard_diameter_for_process(
    diameter: float,
    process: str = "cnc",
    tolerance: float = 0.05,
    clearance_oversize_pct: float | None = None,
) -> list[str]:
    """Match diameter against ISO 273, allowing process clearance oversize for fdm_3dp/sheet_metal.

    Tap-drill holes are NEVER oversized; only clearance holes on fdm_3dp / sheet_metal
    may fall in [ISO Coarse - tol, ISO Coarse * (1 + pct/100) + tol].
    """
    matches = match_standard_diameter(diameter, tolerance=tolerance)
    if matches:
        return matches

    if process not in ("fdm_3dp", "sheet_metal"):
        return []

    pct = 5.0 if clearance_oversize_pct is None else float(clearance_oversize_pct)
    if pct <= 0.0:
        return []

    oversize_matches: list[str] = []
    scale = 1.0 + pct / 100.0
    for thread in ISO_262_PREFERRED_THREADS:
        coarse_d = ISO_273_TABLE[thread]["coarse"]
        lo = coarse_d - tolerance
        hi = coarse_d * scale + tolerance
        if lo <= diameter <= hi:
            oversize_matches.append(f"{thread} clearance ({process} +{pct:.1f}%)")
    return oversize_matches
