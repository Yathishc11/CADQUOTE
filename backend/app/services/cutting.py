"""Feature-based cycle-time model built from cutting mechanics.

The legacy pricing engine estimates machining time from a handful of blended
rates (one MRR band per material, one finishing rate, a face-count power law).
This module instead times each feature from the cutting formulas a machinist
would use, so a deep Ø6 hole, a big roughing cut and a tight-tolerance bore are
each priced for what they are.

Formulas (standard; spindle-speed, feed and MRR forms as published at
https://www.cnccookbook.com/cutting-speed-formulas-lesson-6-and-their-11-pitfalls/
and https://www.cnccookbook.com/material-removal-rate-optimizing-mrr-for-bigger-profits/,
restated in metric):

    RPM          = 1000 * Vc / (pi * D)            (CNC Cookbook: SFM * 3.82 / D_in)
    table feed   = RPM * fz * flutes               (CNC Cookbook: RPM * chip load * flutes)
    MRR          = ae * ap * feed                  (radial depth x axial depth x feed)
    drilling     = depth / (RPM * fn)              (CNC Cookbook: depth / feed rate)
    time         = material to remove / MRR
    power limit  : MRR[cm3/min] = 60 * P[W] / kc   (kc = specific cutting force, N/mm2)

IMPORTANT, read before trusting a number: CNC Cookbook publishes the formulas
but not a complete material table, and nothing for specific cutting force or
titanium. The per-material values in ``CUTTING_DATA`` are typical carbide
starting values of the kind found in tool-maker catalogues. They have NOT been
validated against this shop's tooling or machines, and ``toolpath_efficiency``
is a calibration knob, not a measurement. Treat output as an estimate to be
compared against real machining times, never as ground truth.

Pure standard library on purpose: no database, no CAD kernel. It takes
already-measured features and returns a time breakdown.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

MODEL_VERSION = "feature-v0.2"

# ISO metric coarse pitches (mm): the standard pairing of nominal diameter and pitch.
COARSE_PITCH_MM: Dict[str, float] = {
    "M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0,
    "M8": 1.25, "M10": 1.5, "M12": 1.75, "M14": 2.0, "M16": 2.0, "M20": 2.5, "M24": 3.0,
}

# Standard solid end-mill diameters (mm) the roughing cutter is chosen from.
STANDARD_CUTTERS_MM: Tuple[float, ...] = (6.0, 8.0, 10.0, 12.0, 16.0, 20.0, 25.0)

# Tolerance tiers apply to FINISHING and HOLES only. Roughing is unaffected by a
# tolerance, so (unlike the legacy single multiplier) it is not slowed.
TOLERANCE_FINISH_FACTOR = {"general": 1.0, "precision": 1.35, "tight": 2.0}


@dataclass(frozen=True)
class CuttingData:
    """Carbide cutting starting values for one material family."""

    key: str
    vc_rough: float       # m/min, end mill, roughing
    vc_finish: float      # m/min, end mill, finishing
    fz_rough_per_mm: float  # chip load as mm/tooth per mm of cutter diameter
    vc_drill: float       # m/min, carbide drill
    fn_drill_per_mm: float  # drill feed as mm/rev per mm of drill diameter
    kc: float             # N/mm2, specific cutting force
    flutes: int           # typical end-mill flute count for the family
    source: str = "built-in typical value"  # where the numbers came from (catalogue, page)
    status: str = "unverified"              # "verified" only once checked against the source
    # Optional Sandvik force model kc = kc1 * hm**-mc. kc1 is the force at a 1 mm
    # chip; real milling chips are far thinner, so the working force is higher.
    # When either is missing the fixed ``kc`` above is used instead.
    kc1: Optional[float] = None             # N/mm2 at hm = 1 mm
    mc: Optional[float] = None              # chip-thickness exponent


# Typical ranges only. See the module docstring: unvalidated for any one shop.
CUTTING_DATA: Dict[str, CuttingData] = {
    "aluminum": CuttingData("aluminum", 300.0, 400.0, 0.012, 120.0, 0.025, 700.0, 3),
    "brass": CuttingData("brass", 180.0, 220.0, 0.010, 100.0, 0.020, 800.0, 3),
    "plastic": CuttingData("plastic", 250.0, 300.0, 0.012, 120.0, 0.020, 300.0, 3),
    "steel": CuttingData("steel", 150.0, 180.0, 0.007, 80.0, 0.014, 1700.0, 4),
    "stainless": CuttingData("stainless", 90.0, 110.0, 0.005, 45.0, 0.010, 2200.0, 4),
    "titanium": CuttingData("titanium", 50.0, 60.0, 0.004, 30.0, 0.008, 1500.0, 4),
}


@dataclass(frozen=True)
class MachineSpec:
    """The machine the part is cut on. Defaults describe a mid-size VMC."""

    spindle_kw: float = 7.5          # continuous spindle power
    drive_efficiency: float = 0.8    # share of spindle power reaching the cut
    max_rpm: float = 8000.0
    rapid_mm_min: float = 24000.0
    tool_change_s: float = 6.0       # chip-to-chip
    # Share of the ideal (tool/power-limited) removal rate achieved over a real
    # toolpath: air cuts, corners, partial engagement, tool wear. This is the
    # calibration knob; fit it to actual machining times.
    toolpath_efficiency: float = 0.40
    finish_efficiency: float = 0.50
    # Minutes of toolpath overhead per B-rep face (entries, retracts, corner
    # slow-downs). 0 until fitted to real times; see calibration.py.
    face_overhead_min: float = 0.0
    # Finishing stepover as a share of cutter diameter. Flat faces are surfaced
    # with wide, overlapping passes; curved (contoured) surfaces need a fine
    # stepover to keep scallops within tolerance. Shop-practice defaults, not
    # catalogue values: set them from real programs.
    flat_stepover_ratio: float = 0.60
    curved_stepover_ratio: float = 0.25


@dataclass(frozen=True)
class Hole:
    diameter_mm: float
    depth_mm: Optional[float] = None  # None when unknown (e.g. STL): assumed 2 x diameter


@dataclass(frozen=True)
class PartFeatures:
    volume_cm3: float
    surface_area_cm2: float
    bbox_cm: Tuple[float, float, float]
    holes: Tuple[Hole, ...] = field(default_factory=tuple)
    face_count: Optional[int] = None
    # Area of planar faces (cm2) from the exact B-rep; None when unknown (STL, or
    # a STEP analysed before this was recorded). Unknown means all area is
    # treated as curved, the slower and safer assumption.
    planar_area_cm2: Optional[float] = None


# --- Formulas ---------------------------------------------------------------

def rpm_for_surface_speed(vc_m_min: float, diameter_mm: float, max_rpm: float) -> float:
    """Spindle speed for a surface speed, capped at the machine's maximum."""
    if diameter_mm <= 0:
        raise ValueError("diameter must be positive")
    return min(1000.0 * vc_m_min / (math.pi * diameter_mm), max_rpm)


def table_feed_mm_min(rpm: float, fz_mm: float, flutes: int) -> float:
    return rpm * fz_mm * flutes


def mrr_cm3_min(ae_mm: float, ap_mm: float, feed_mm_min: float) -> float:
    return ae_mm * ap_mm * feed_mm_min / 1000.0


def power_limited_mrr_cm3_min(kc_n_mm2: float, spindle_kw: float, efficiency: float) -> float:
    """Highest removal rate the spindle can sustain: MRR = 60 * P / kc."""
    return 60.0 * spindle_kw * 1000.0 * efficiency / kc_n_mm2


def roughing_cutter_mm(bbox_cm: Sequence[float]) -> float:
    """Largest standard end mill no wider than half the part's smallest dimension.

    A first approximation. Real pocket and corner-radius recognition (planned)
    replaces it with the cutter each pocket actually allows.
    """
    smallest_mm = max(min(bbox_cm) * 10.0, 0.0)
    fits = [d for d in STANDARD_CUTTERS_MM if d <= 0.5 * smallest_mm]
    return fits[-1] if fits else STANDARD_CUTTERS_MM[0]


ROUGHING_AE_RATIO = 0.45  # radial engagement as a share of cutter diameter


def mean_chip_thickness_mm(fz_mm: float, ae_ratio: float = ROUGHING_AE_RATIO) -> float:
    """Mean chip thickness for side milling, hm = fz * sqrt(ae / D).

    The usual approximation for radial engagement up to about half the diameter.
    """
    return fz_mm * math.sqrt(max(ae_ratio, 0.0))


def operating_kc(cut: CuttingData, hm_mm: float) -> Tuple[float, str]:
    """Specific cutting force at the working chip thickness, and how it was found.

    kc = kc1 * hm**-mc when the material has both constants, else the fixed ``kc``.
    The rake-angle correction is not applied (tool geometry is not modelled).
    """
    if cut.kc1 is not None and cut.mc is not None and hm_mm > 0:
        return cut.kc1 * hm_mm ** (-cut.mc), f"kc1 {cut.kc1:g} x hm {hm_mm:.3f}^-{cut.mc:g}"
    return cut.kc, "fixed kc (no kc1/mc for this material)"


def roughing_rate(cut: CuttingData, machine: MachineSpec, cutter_mm: float) -> Dict[str, Any]:
    """Effective roughing removal rate, with the limit that set it."""
    rpm = rpm_for_surface_speed(cut.vc_rough, cutter_mm, machine.max_rpm)
    fz = cut.fz_rough_per_mm * cutter_mm
    feed = table_feed_mm_min(rpm, fz, cut.flutes)
    tool_limited = mrr_cm3_min(ROUGHING_AE_RATIO * cutter_mm, 1.0 * cutter_mm, feed)
    kc, kc_basis = operating_kc(cut, mean_chip_thickness_mm(fz))
    power_limited = power_limited_mrr_cm3_min(kc, machine.spindle_kw, machine.drive_efficiency)
    ideal = min(tool_limited, power_limited)
    return {
        "rpm": rpm,
        "feed_mm_min": feed,
        "tool_limited_cm3_min": tool_limited,
        "power_limited_cm3_min": power_limited,
        "limited_by": "spindle power" if power_limited < tool_limited else "tool feed",
        "kc_n_mm2": kc,
        "kc_basis": kc_basis,
        "effective_cm3_min": ideal * machine.toolpath_efficiency,
    }


def finishing_rate_cm2_min(
    cut: CuttingData, machine: MachineSpec, cutter_mm: float = 10.0, stepover_ratio: Optional[float] = None
) -> float:
    """Area covered per minute by a finishing pass.

    ``stepover_ratio`` is the share of the cutter diameter advanced per pass;
    it defaults to the curved-surface value (the slower one).
    """
    ratio = machine.curved_stepover_ratio if stepover_ratio is None else stepover_ratio
    rpm = rpm_for_surface_speed(cut.vc_finish, cutter_mm, machine.max_rpm)
    feed = table_feed_mm_min(rpm, 0.6 * cut.fz_rough_per_mm * cutter_mm, cut.flutes)
    return ratio * cutter_mm * feed / 100.0 * machine.finish_efficiency


def _thread_for(diameter_mm: float) -> Optional[str]:
    """Metric thread whose standard tap-drill size matches this hole, if any."""
    from app.services.threads import TAP_DRILL_SIZES_MM, TOLERANCE_MM

    for name, drill in TAP_DRILL_SIZES_MM.items():
        if abs(diameter_mm - drill) <= TOLERANCE_MM:
            return name
    return None


def hole_operations(
    cut: CuttingData, machine: MachineSpec, hole: Hole, tolerance_tier: str, rough_mrr: float, finish_rate: float
) -> Dict[str, Any]:
    """Time every operation a hole needs: spot, drill (with pecking), tap/ream/bore."""
    d = hole.diameter_mm
    assumed_depth = hole.depth_mm is None or hole.depth_mm <= 0
    depth = 2.0 * d if assumed_depth else float(hole.depth_mm)
    ops: List[Dict[str, Any]] = []
    tools: Set[str] = set()

    def add(name: str, seconds: float) -> None:
        ops.append({"op": name, "seconds": round(seconds, 2)})

    add("position", 1.5)

    if d > 20.0:
        # Too large to drill solid: drill a 16 mm pilot, then mill out the rest by
        # helical interpolation and finish the bore wall.
        pilot = _drill_seconds(cut, machine, 16.0, depth)
        tools.add("drill Ø16 (pilot)")
        add("pilot drill", pilot["seconds"])
        remainder_cm3 = math.pi / 4.0 * (d**2 - 16.0**2) * depth / 1000.0
        add("interpolate bore", remainder_cm3 / max(rough_mrr, 0.1) * 60.0)
        wall_cm2 = math.pi * d * depth / 100.0
        factor = TOLERANCE_FINISH_FACTOR.get(tolerance_tier, 1.0)
        add("finish bore wall", wall_cm2 / max(finish_rate, 0.1) * 60.0 * factor)
        tools.add("end mill (interpolation)")
    else:
        if d >= 3.0:
            add("spot drill", 2.0)
            tools.add("spot drill")
        drilled = _drill_seconds(cut, machine, d, depth)
        add("drill", drilled["seconds"])
        if drilled["pecks"]:
            add(f"peck x{drilled['pecks']}", drilled["peck_seconds"])
        tools.add(f"drill Ø{d:g}")

        thread = _thread_for(d)
        if thread:
            nominal = float(thread[1:])
            pitch = COARSE_PITCH_MM[thread]
            tap_rpm = min(1000.0 * 0.25 * cut.vc_drill / (math.pi * nominal), 1500.0, machine.max_rpm)
            thread_depth = min(depth, 2.0 * nominal)
            add(f"tap {thread}", 2.0 * thread_depth / (tap_rpm * pitch) * 60.0 + 1.0)
            tools.add(f"tap {thread}")
        elif 3.0 <= d <= 20.0 and tolerance_tier in ("precision", "tight"):
            ream_rpm = rpm_for_surface_speed(0.5 * cut.vc_drill, d, machine.max_rpm)
            ream_feed = 2.0 * min(max(cut.fn_drill_per_mm * d, 0.015), 0.40) * ream_rpm
            ream = (depth + 0.3 * d) / ream_feed * 60.0 + 2.0
            add("ream", ream)
            tools.add(f"reamer Ø{d:g}")
            if tolerance_tier == "tight":
                add("finish bore", ream * 1.0 + 4.0)
                tools.add("boring bar")

    return {
        "diameter_mm": d,
        "depth_mm": round(depth, 2),
        "depth_assumed": assumed_depth,
        "operations": ops,
        "seconds": sum(o["seconds"] for o in ops),
        "tools": sorted(tools),
    }


def _drill_seconds(cut: CuttingData, machine: MachineSpec, d: float, depth: float) -> Dict[str, Any]:
    rpm = rpm_for_surface_speed(cut.vc_drill, d, machine.max_rpm)
    fn = min(max(cut.fn_drill_per_mm * d, 0.015), 0.40)
    feed = rpm * fn
    cutting_s = (depth + 0.3 * d) / feed * 60.0  # 0.3 d: drill point to full diameter
    pecks = 0
    peck_s = 0.0
    if depth / d > 3.0:
        # Deep hole: peck so chips clear. Each peck retracts to the top and returns.
        peck_depth = 1.5 * d
        pecks = int(math.ceil(depth / peck_depth))
        travel = sum(2.0 * min(k * peck_depth, depth) for k in range(1, pecks + 1))
        peck_s = travel / machine.rapid_mm_min * 60.0 + 0.3 * pecks
    return {"seconds": cutting_s, "pecks": pecks, "peck_seconds": peck_s}


# --- The estimate -----------------------------------------------------------

def estimate_cycle(
    features: PartFeatures,
    material_key: str,
    machine: Optional[MachineSpec] = None,
    tolerance_tier: str = "general",
    data: Optional[Mapping[str, CuttingData]] = None,
) -> Dict[str, Any]:
    """Cutting cycle time for one part (excluding setup handling), with a full breakdown."""
    machine = machine or MachineSpec()
    tier = tolerance_tier if tolerance_tier in TOLERANCE_FINISH_FACTOR else "general"
    table = data if data is not None else CUTTING_DATA
    cut = table.get(material_key) or table.get("steel") or CUTTING_DATA["steel"]
    assumptions: List[str] = []
    if material_key not in table:
        assumptions.append(f"Unknown material family '{material_key}': steel cutting data used.")

    bbox_cm = tuple(max(float(v), 0.0) for v in features.bbox_cm)
    box_cm3 = bbox_cm[0] * bbox_cm[1] * bbox_cm[2]

    cutter = roughing_cutter_mm(bbox_cm)
    rough = roughing_rate(cut, machine, cutter)
    finish_rate = finishing_rate_cm2_min(cut, machine)  # curved-surface rate
    flat_rate = finishing_rate_cm2_min(cut, machine, stepover_ratio=machine.flat_stepover_ratio)

    # Holes first, so their volume and wall area are not charged twice.
    hole_reports = [hole_operations(cut, machine, h, tier, rough["effective_cm3_min"], finish_rate) for h in features.holes]
    holes_s = sum(h["seconds"] for h in hole_reports)
    hole_volume_cm3 = sum(math.pi / 4.0 * h.diameter_mm**2 * r["depth_mm"] for h, r in zip(features.holes, hole_reports)) / 1000.0
    hole_wall_cm2 = sum(math.pi * h.diameter_mm * r["depth_mm"] for h, r in zip(features.holes, hole_reports)) / 100.0
    if any(r["depth_assumed"] for r in hole_reports):
        assumptions.append("Some hole depths are unknown (no exact B-rep); assumed 2 x diameter.")

    removal_cm3 = max(box_cm3 - features.volume_cm3 - hole_volume_cm3, 0.0)
    rough_min = removal_cm3 / max(rough["effective_cm3_min"], 0.1)

    finish_area_cm2 = max(features.surface_area_cm2 - hole_wall_cm2, 0.0)
    if features.planar_area_cm2 is None:
        flat_cm2 = 0.0
        assumptions.append("Flat vs curved area unknown (no exact B-rep): all surface finished as curved.")
    else:
        flat_cm2 = min(max(features.planar_area_cm2, 0.0), finish_area_cm2)
    curved_cm2 = finish_area_cm2 - flat_cm2
    tol_factor = TOLERANCE_FINISH_FACTOR[tier]
    finish_min = (flat_cm2 / max(flat_rate, 0.1) + curved_cm2 / max(finish_rate, 0.1)) * tol_factor

    tools: Set[str] = {f"rough end mill Ø{cutter:g}", "finish end mill Ø10"}
    for r in hole_reports:
        tools.update(r["tools"])
    tool_change_min = len(tools) * machine.tool_change_s / 60.0

    holes_min = holes_s / 60.0
    overhead_min = machine.face_overhead_min * (features.face_count or 0)
    total = rough_min + holes_min + finish_min + tool_change_min + overhead_min
    lines = [
        {"name": "Roughing", "minutes": round(rough_min, 4),
         "basis": f"{removal_cm3:.1f} cm3 at {rough['effective_cm3_min']:.1f} cm3/min "
                  f"(limited by {rough['limited_by']}, {cutter:g} mm cutter)"},
        {"name": "Holes", "minutes": round(holes_min, 4), "basis": f"{len(hole_reports)} hole(s), each timed from diameter and depth"},
        {"name": "Finishing", "minutes": round(finish_min, 4),
         "basis": f"{flat_cm2:.1f} cm2 flat at {flat_rate:.1f} cm2/min + {curved_cm2:.1f} cm2 curved at "
                  f"{finish_rate:.1f} cm2/min, tolerance x{tol_factor:g}"},
        {"name": "Tool changes", "minutes": round(tool_change_min, 4), "basis": f"{len(tools)} distinct tools"},
    ]
    if overhead_min > 0:
        lines.append({"name": "Feature overhead", "minutes": round(overhead_min, 4),
                      "basis": f"{features.face_count} faces x {machine.face_overhead_min:g} min"})
    return {
        "model_version": MODEL_VERSION,
        "total_min": round(total, 4),
        "lines": lines,
        "tools": sorted(tools),
        "holes": hole_reports,
        "roughing": {k: round(v, 3) if isinstance(v, float) else v for k, v in rough.items()},
        "assumptions": assumptions,
        "calibration": {
            "toolpath_efficiency": machine.toolpath_efficiency,
            "finish_efficiency": machine.finish_efficiency,
            "face_overhead_min": machine.face_overhead_min,
            "cutting_data_source": cut.source,
            "cutting_data_status": cut.status,
        },
    }


# --- Configuration from a cited file ----------------------------------------
#
# Cutting data and machine specs can be supplied as JSON, so catalogue values
# (with their source and page) and calibrated efficiencies are data, not code.

class ConfigError(ValueError):
    """The model config file is missing, malformed or out of range."""


@dataclass(frozen=True)
class ModelConfig:
    cutting_data: Mapping[str, CuttingData]
    machine: MachineSpec
    source: str = "built-in defaults"
    provenance: Mapping[str, Any] = field(default_factory=dict)


DEFAULT_CONFIG = ModelConfig(cutting_data=CUTTING_DATA, machine=MachineSpec())

_CUT_NUMERIC = ("vc_rough", "vc_finish", "fz_rough_per_mm", "vc_drill", "fn_drill_per_mm", "kc")
_MACHINE_RANGES = {
    "spindle_kw": (0.5, 200.0),
    "drive_efficiency": (0.2, 1.0),
    "max_rpm": (500.0, 60000.0),
    "rapid_mm_min": (1000.0, 100000.0),
    "tool_change_s": (0.5, 120.0),
    "toolpath_efficiency": (0.02, 1.0),
    "finish_efficiency": (0.02, 1.0),
    "face_overhead_min": (0.0, 5.0),
    "flat_stepover_ratio": (0.05, 0.95),
    "curved_stepover_ratio": (0.02, 0.95),
}


def parse_config(raw: Mapping[str, Any], source: str = "inline") -> ModelConfig:
    """Validate a config mapping. Unspecified machine fields keep their defaults;
    cutting data given for a material replaces the built-in entry for it."""
    if not isinstance(raw, Mapping):
        raise ConfigError("config must be a JSON object")
    machine_raw = raw.get("machine") or {}
    unknown = set(machine_raw) - set(_MACHINE_RANGES)
    if unknown:
        raise ConfigError(f"unknown machine field(s): {sorted(unknown)}")
    values: Dict[str, float] = {}
    for name, (lo, hi) in _MACHINE_RANGES.items():
        if name in machine_raw:
            v = machine_raw[name]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
                raise ConfigError(f"machine.{name} must be a number between {lo:g} and {hi:g}, got {v!r}")
            values[name] = float(v)
    machine = replace(DEFAULT_CONFIG.machine, **values)

    table: Dict[str, CuttingData] = dict(CUTTING_DATA)
    for key, entry in (raw.get("cutting_data") or {}).items():
        if not isinstance(entry, Mapping):
            raise ConfigError(f"cutting_data.{key} must be an object")
        for n in _CUT_NUMERIC:
            v = entry.get(n)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                raise ConfigError(f"cutting_data.{key}.{n} must be a positive number, got {v!r}")
        flutes = entry.get("flutes", 3)
        if isinstance(flutes, bool) or not isinstance(flutes, int) or not 1 <= flutes <= 12:
            raise ConfigError(f"cutting_data.{key}.flutes must be an integer from 1 to 12")
        kc1, mc = entry.get("kc1"), entry.get("mc")
        if (kc1 is None) != (mc is None):
            raise ConfigError(f"cutting_data.{key}: give both kc1 and mc, or neither")
        if kc1 is not None:
            if isinstance(kc1, bool) or not isinstance(kc1, (int, float)) or kc1 <= 0:
                raise ConfigError(f"cutting_data.{key}.kc1 must be a positive number, got {kc1!r}")
            if isinstance(mc, bool) or not isinstance(mc, (int, float)) or not 0.0 < mc < 1.0:
                raise ConfigError(f"cutting_data.{key}.mc must be a number between 0 and 1, got {mc!r}")
        status = str(entry.get("status", "unverified"))
        if status not in ("verified", "unverified"):
            raise ConfigError(f"cutting_data.{key}.status must be 'verified' or 'unverified'")
        table[key] = CuttingData(
            key=key, flutes=flutes, source=str(entry.get("source", "unspecified")), status=status,
            kc1=None if kc1 is None else float(kc1), mc=None if mc is None else float(mc),
            **{n: float(entry[n]) for n in _CUT_NUMERIC},
        )
    return ModelConfig(cutting_data=table, machine=machine, source=source, provenance=dict(raw.get("provenance") or {}))


_CONFIG_CACHE: Dict[Tuple[str, float], ModelConfig] = {}


def get_config(path: Optional[str]) -> ModelConfig:
    """Load (and cache by modification time) the config file, or the defaults if no path.

    A bad file raises ConfigError rather than silently falling back: a typo in a
    calibrated value should be loud, not quietly priced with defaults.
    """
    if not path:
        return DEFAULT_CONFIG
    try:
        stamp = os.path.getmtime(path)
    except OSError as exc:
        raise ConfigError(f"cannot read model config {path!r}: {exc}") from exc
    cached = _CONFIG_CACHE.get((path, stamp))
    if cached is not None:
        return cached
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot parse model config {path!r}: {exc}") from exc
    cfg = parse_config(raw, source=path)
    _CONFIG_CACHE.clear()
    _CONFIG_CACHE[(path, stamp)] = cfg
    return cfg
