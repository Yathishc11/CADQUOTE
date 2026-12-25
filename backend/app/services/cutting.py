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
# Pockets can force smaller cutters than the part's general roughing cutter.
POCKET_CUTTERS_MM: Tuple[float, ...] = (3.0, 4.0) + STANDARD_CUTTERS_MM

# Tolerance tiers apply to FINISHING and HOLES only. Roughing is unaffected by a
# tolerance, so (unlike the legacy single multiplier) it is not slowed.
TOLERANCE_FINISH_FACTOR = {"general": 1.0, "precision": 1.35, "tight": 2.0}

# What a part-level tier means as a symmetric +/- tolerance (mm); the labels the pricing
# engine shows customers: General +/-0.10, Precision +/-0.05, Tight +/-0.01.
TIER_PLUS_MINUS_MM = {"general": 0.10, "precision": 0.05, "tight": 0.01}

# ISO 286-1 tolerance widths (micrometres) for nominal-size ranges up to these diameters (mm).
# Typed from the standard's tables, NOT checked against a licensed copy: verify before relying on them.
_IT_RANGE_MAX_MM = (3, 6, 10, 18, 30, 50, 80, 120, 180)
_IT_UM = {
    6: (6, 8, 9, 11, 13, 16, 19, 22, 25),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250),
}


def iso_it_um(diameter_mm: float, grade: int) -> float:
    """ISO 286-1 tolerance width (um) for an IT grade (6, 7 or 11) at this nominal diameter."""
    for i, upper in enumerate(_IT_RANGE_MAX_MM):
        if diameter_mm <= upper:
            return float(_IT_UM[grade][i])
    return float(_IT_UM[grade][-1])


def hole_process(diameter_mm: float, plus_minus_mm: float) -> str:
    """The cheapest process that holds a hole's tolerance band (2 x +/-).

    drill      band at or above IT11 (a good carbide drill holds this)
    ream       IT7 up to IT11 (a reamer holds H7; most 'tight' holes are this)
    bore       IT6 up to IT7 (fine boring)
    secondary  tighter than IT6: needs grinding, honing or jig boring; priced as boring and flagged
    """
    band_um = 2.0 * plus_minus_mm * 1000.0
    if band_um >= iso_it_um(diameter_mm, 11):
        return "drill"
    if band_um >= iso_it_um(diameter_mm, 7):
        return "ream"
    if band_um >= iso_it_um(diameter_mm, 6):
        return "bore"
    return "secondary"


# Inspection effort and lead time when tolerances are given per feature. The part tiers say
# what inspecting a WHOLE part to that tier costs (x1.5 precision, x2.5 tight; +0.5 / +1.5 days).
# A single toleranced feature costs a share of that: its class counts toward the whole-part
# figure and reaches it at INSPECTION_FULL_AT such features. Judgement, not measured.
INSPECTION_MULTIPLIER = {"precision": 1.5, "tight": 2.5}
LEAD_TIME_DAYS = {"precision": 0.5, "tight": 1.5}
INSPECTION_FULL_AT = 8


def feature_tolerance_burden(classes: Mapping[str, int]) -> Dict[str, Any]:
    """Inspection multiplier and extra lead-time days from the toleranced features.

    ``classes`` counts features by class: "precision" (reamed holes, milled +/-0.03 to 0.10) and
    "tight" (bored holes, milled below +/-0.03). Each class adds its whole-part uplift scaled by
    count / INSPECTION_FULL_AT, capped at that uplift, so many features approach the old
    whole-part figure and one feature costs an eighth of it.
    """
    multiplier = 1.0
    days = 0.0
    for cls in ("precision", "tight"):
        share = min(1.0, max(int(classes.get(cls, 0)), 0) / INSPECTION_FULL_AT)
        multiplier += (INSPECTION_MULTIPLIER[cls] - 1.0) * share
        days += LEAD_TIME_DAYS[cls] * share
    return {"inspection_multiplier": min(multiplier, INSPECTION_MULTIPLIER["tight"]),
            "lead_time_add_days": min(days, LEAD_TIME_DAYS["tight"])}


def surface_tolerance_factor(plus_minus_mm: float) -> float:
    """Finishing-time multiplier for a milled dimension, by its +/- tolerance (mm).

    Matches the part tiers: +/-0.10 -> 1.0, +/-0.05 -> 1.35, +/-0.01 -> 2.0. Judgement,
    to be replaced with fitted values; below +/-0.01 it stays 2.0 and the dimension is flagged.
    """
    if plus_minus_mm >= 0.10:
        return 1.0
    if plus_minus_mm >= 0.03:
        return 1.35
    return 2.0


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
    "steel": CuttingData("steel", 150.0, 180.0, 0.007, 114.0, 0.019, 1700.0, 4,
                         source="built-in typical value; vc_drill/fn_drill = 60% of the median Seco Feedmax SD203A/SD205A "
                                "start values for SMG P1-P8, drill diameters 5-12 mm (Seco Holemaking catalogue 2026.2, "
                                "cutting data pp.143-146): median vc 190 m/min, f 0.032 x D"),
    "stainless": CuttingData("stainless", 90.0, 110.0, 0.005, 45.0, 0.010, 2200.0, 4),
    "titanium": CuttingData("titanium", 50.0, 60.0, 0.004, 33.0, 0.010, 1500.0, 4,
                            source="built-in typical value; vc_drill/fn_drill = 60% of the median Seco Feedmax SD203A/SD205A "
                                   "start values for SMG S11-S13 (Seco's titanium groups: low alloyed, TiAl6V4 and near-beta/beta; "
                                   "confirmed in the catalogue's material-group table), drill diameters 5-12 mm "
                                   "(Seco Holemaking catalogue 2026.2): median vc 55 m/min, f 0.017 x D"),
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
    # Per-feature requirements (customer, estimator or a CONFIRMED drawing read).
    tolerance_tier: Optional[str] = None  # overrides the part tier for this hole only
    tolerance_mm: Optional[float] = None  # this hole's own +/- tolerance; wins over the tier
    thread: Optional[str] = None          # e.g. "M6": tap this thread even if the size is not a tap drill


@dataclass(frozen=True)
class Dimension:
    """A milled dimension with its own tolerance: the area it governs and its +/- (mm)."""

    area_cm2: float
    tolerance_mm: float
    label: str = ""


@dataclass(frozen=True)
class Pocket:
    """A milled pocket. Its corner radius decides the largest cutter that fits."""

    area_cm2: float                           # floor area
    depth_mm: float
    min_corner_radius_mm: Optional[float] = None  # None: unknown, general cutter assumed
    perimeter_mm: Optional[float] = None          # None: estimated as a square of the same area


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
    pockets: Tuple[Pocket, ...] = field(default_factory=tuple)
    # Required surface roughness Ra in micrometres, if specified. Finer than the
    # default finishing leaves slows finishing (see ``_finish_requirement``).
    surface_roughness_ra_um: Optional[float] = None
    dimensions: Tuple[Dimension, ...] = field(default_factory=tuple)
    # "part": the part tier applies to every feature without its own tolerance.
    # "feature": a person gave tolerances per feature, so the rest are general.
    tolerance_scope: str = "part"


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


def pocket_cutter_mm(pocket: Pocket, fallback_mm: float) -> float:
    """Largest standard cutter whose diameter fits twice the pocket's corner radius."""
    if not pocket.min_corner_radius_mm or pocket.min_corner_radius_mm <= 0:
        return fallback_mm
    fits = [d for d in POCKET_CUTTERS_MM if d <= 2.0 * pocket.min_corner_radius_mm]
    return fits[-1] if fits else POCKET_CUTTERS_MM[0]


# Engineering judgement, NOT measured: finer finishes need slower passes. Replace
# with fitted values once timed parts with a roughness requirement exist.
RA_FLAT_PENALTY = ((0.8, 1.5), (1.6, 1.15))  # (Ra <= um, time multiplier)
RA_BASELINE_UM = 3.2  # the standard machined finish; Ra at or above this costs nothing extra


def _finish_requirement(ra_um: Optional[float], machine: MachineSpec, cutter_mm: float) -> Dict[str, float]:
    """How a roughness requirement changes flat and curved finishing.

    Curved: cusp height h = s^2 / (8 R), so stepover s grows as the square root of the
    allowed Ra. The default stepover is taken to give the baseline Ra 3.2 um, so a finer Ra
    scales it by sqrt(Ra / 3.2): Ra 1.6 -> x0.71, Ra 0.8 -> x0.50, Ra 0.4 -> x0.35.
    Ra at or above 3.2 changes nothing.
    Flat: a time multiplier from ``RA_FLAT_PENALTY`` (Ra 0.8 or finer x1.5, up to 1.6 x1.15).
    """
    curved_ratio = machine.curved_stepover_ratio
    flat_mult = 1.0
    if ra_um and ra_um > 0:
        if ra_um < RA_BASELINE_UM:
            curved_ratio = curved_ratio * math.sqrt(ra_um / RA_BASELINE_UM)
        for limit, mult in RA_FLAT_PENALTY:
            if ra_um <= limit:
                flat_mult = mult
                break
    return {"curved_ratio": curved_ratio, "flat_mult": flat_mult}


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
    """Time every operation a hole needs: spot, drill (with pecking), tap/ream/bore.

    The finishing operation follows the hole's own tolerance: its +/- value if given, else
    its tier, else the part tier (``tolerance_tier``). A +/-0.01 hole at Ø8 is reamed (IT7),
    not bored; boring is added only when the band is tighter than a reamer holds.
    """
    d = hole.diameter_mm
    if hole.tolerance_mm is not None and hole.tolerance_mm > 0:
        pm = float(hole.tolerance_mm)
    elif hole.tolerance_tier in TIER_PLUS_MINUS_MM:
        pm = TIER_PLUS_MINUS_MM[hole.tolerance_tier]
    else:
        pm = TIER_PLUS_MINUS_MM.get(tolerance_tier, TIER_PLUS_MINUS_MM["general"])
    process = hole_process(d, pm)
    assumed_depth = hole.depth_mm is None or hole.depth_mm <= 0
    depth = 2.0 * d if assumed_depth else float(hole.depth_mm)
    ops: List[Dict[str, Any]] = []
    tools: Set[str] = set()
    uses: Dict[Tuple[str, float, str], float] = {}

    def add(name: str, seconds: float, tool: Optional[Tuple[str, float, str]] = None) -> None:
        ops.append({"op": name, "seconds": round(seconds, 2)})
        if tool is not None:
            uses[tool] = uses.get(tool, 0.0) + seconds

    add("position", 1.5)
    spot = ("spot drill", 0.0, "")

    if d > 20.0:
        # Too large to drill solid: drill a 16 mm pilot, then mill out the rest by
        # helical interpolation and finish the bore wall.
        pilot = _drill_seconds(cut, machine, 16.0, depth)
        tools.add("drill Ø16 (pilot)")
        add("pilot drill", pilot["seconds"], ("drill", 16.0, ""))
        remainder_cm3 = math.pi / 4.0 * (d**2 - 16.0**2) * depth / 1000.0
        add("interpolate bore", remainder_cm3 / max(rough_mrr, 0.1) * 60.0, ("end mill", 10.0, ""))
        wall_cm2 = math.pi * d * depth / 100.0
        factor = {"drill": 1.0, "ream": 1.35}.get(process, 2.0)
        add("finish bore wall", wall_cm2 / max(finish_rate, 0.1) * 60.0 * factor, ("end mill", 10.0, ""))
        tools.add("end mill (interpolation)")
    else:
        if d >= 3.0:
            add("spot drill", 2.0, spot)
            tools.add("spot drill")
        drilled = _drill_seconds(cut, machine, d, depth)
        add("drill", drilled["seconds"], ("drill", d, ""))
        if drilled["pecks"]:
            add(f"peck x{drilled['pecks']}", drilled["peck_seconds"], ("drill", d, ""))
        tools.add(f"drill Ø{d:g}")

        thread = hole.thread if hole.thread in COARSE_PITCH_MM else _thread_for(d)
        if thread:
            nominal = float(thread[1:])
            pitch = COARSE_PITCH_MM[thread]
            tap_rpm = min(1000.0 * 0.25 * cut.vc_drill / (math.pi * nominal), 1500.0, machine.max_rpm)
            thread_depth = min(depth, 2.0 * nominal)
            add(f"tap {thread}", 2.0 * thread_depth / (tap_rpm * pitch) * 60.0 + 1.0, ("tap", nominal, thread))
            tools.add(f"tap {thread}")
        elif 3.0 <= d <= 20.0 and process != "drill":
            ream_rpm = rpm_for_surface_speed(0.5 * cut.vc_drill, d, machine.max_rpm)
            ream_feed = 2.0 * min(max(cut.fn_drill_per_mm * d, 0.015), 0.40) * ream_rpm
            ream = (depth + 0.3 * d) / ream_feed * 60.0 + 2.0
            if process == "ream":
                add("ream", ream, ("reamer", d, ""))
                tools.add(f"reamer Ø{d:g}")
            else:  # bore, or secondary (priced as boring, flagged below)
                add("finish bore", ream * 1.0 + 4.0, ("boring bar", d, ""))
                tools.add("boring bar")

    return {
        "diameter_mm": d,
        "depth_mm": round(depth, 2),
        "depth_assumed": assumed_depth,
        "operations": ops,
        "seconds": sum(o["seconds"] for o in ops),
        "tools": sorted(tools),
        "tool_seconds": [{"kind": k, "diameter_mm": dm, "thread": th, "seconds": round(sec, 2)}
                         for (k, dm, th), sec in uses.items()],
        "tolerance_tier": tolerance_tier,
        "tolerance_pm_mm": pm,
        "process": process,
        "needs_secondary": process == "secondary",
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
    confidence: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Cutting cycle time for one part (excluding setup handling), with a full breakdown."""
    machine = machine or MachineSpec()
    part_tier = tolerance_tier if tolerance_tier in TOLERANCE_FINISH_FACTOR else "general"
    # With tolerances given per feature, the part tier no longer applies to the rest.
    tier = part_tier if features.tolerance_scope == "part" else "general"
    table = data if data is not None else CUTTING_DATA
    cut = table.get(material_key) or table.get("steel") or CUTTING_DATA["steel"]
    assumptions: List[str] = []
    if material_key not in table:
        assumptions.append(f"Unknown material family '{material_key}': steel cutting data used.")

    bbox_cm = tuple(max(float(v), 0.0) for v in features.bbox_cm)
    box_cm3 = bbox_cm[0] * bbox_cm[1] * bbox_cm[2]

    cutter = roughing_cutter_mm(bbox_cm)
    rough = roughing_rate(cut, machine, cutter)
    req = _finish_requirement(features.surface_roughness_ra_um, machine, 10.0)
    finish_rate = finishing_rate_cm2_min(cut, machine, stepover_ratio=req["curved_ratio"])  # curved
    flat_rate = finishing_rate_cm2_min(cut, machine, stepover_ratio=machine.flat_stepover_ratio) / req["flat_mult"]

    # Holes first, so their volume and wall area are not charged twice.
    hole_reports = [hole_operations(cut, machine, h, tier, rough["effective_cm3_min"], finish_rate) for h in features.holes]
    holes_s = sum(h["seconds"] for h in hole_reports)
    hole_volume_cm3 = sum(math.pi / 4.0 * h.diameter_mm**2 * r["depth_mm"] for h, r in zip(features.holes, hole_reports)) / 1000.0
    hole_wall_cm2 = sum(math.pi * h.diameter_mm * r["depth_mm"] for h, r in zip(features.holes, hole_reports)) / 100.0
    if any(r["depth_assumed"] for r in hole_reports):
        assumptions.append("Some hole depths are unknown (no exact B-rep); assumed 2 x diameter.")

    tol_factor = TOLERANCE_FINISH_FACTOR[tier]
    removal_cm3 = max(box_cm3 - features.volume_cm3 - hole_volume_cm3, 0.0)
    finish_area_cm2 = max(features.surface_area_cm2 - hole_wall_cm2, 0.0)
    planar_left = None if features.planar_area_cm2 is None else max(features.planar_area_cm2, 0.0)
    if features.tolerance_scope == "feature":
        assumptions.append("Tolerances were given per feature: features without one are priced at general tolerance, "
                           "not at the part tier.")
    for r in hole_reports:
        if r["needs_secondary"]:
            assumptions.append(f"Hole Ø{r['diameter_mm']:g} +/-{r['tolerance_pm_mm']:g} mm is tighter than boring holds "
                               "(IT6): needs grinding, honing or jig boring. Priced as boring only.")

    # Dimensions with their own tolerance: their area is finished at that tolerance's
    # factor, separately from the rest of the surface.
    dimension_reports: List[Dict[str, Any]] = []
    dimension_finish_min = 0.0
    for dm in features.dimensions:
        if dm.area_cm2 <= 0 or dm.tolerance_mm <= 0:
            continue
        area = min(dm.area_cm2, finish_area_cm2)
        use_flat = planar_left is not None and planar_left > 0
        rate = flat_rate if use_flat else finish_rate
        factor = surface_tolerance_factor(dm.tolerance_mm)
        minutes = area / max(rate, 0.1) * factor
        dimension_finish_min += minutes
        finish_area_cm2 -= area
        if planar_left is not None:
            planar_left = max(planar_left - area, 0.0)
        dimension_reports.append({"label": dm.label, "area_cm2": round(area, 3), "tolerance_pm_mm": dm.tolerance_mm,
                                  "factor": factor, "minutes": round(minutes, 4),
                                  "needs_secondary": dm.tolerance_mm < 0.01})
        if dm.tolerance_mm < 0.01:
            assumptions.append(f"Dimension '{dm.label or 'unnamed'}' +/-{dm.tolerance_mm:g} mm is tighter than milling "
                               "holds reliably: may need grinding. Priced at the tightest milling factor only.")

    # Pockets: removed and finished with the cutter their corner radius allows,
    # then taken out of the general roughing volume and finishing area.
    pocket_reports: List[Dict[str, Any]] = []
    pocket_rough_min = pocket_finish_min = 0.0
    tool_min: Dict[Tuple[str, float, str], float] = {}
    for pk in features.pockets:
        if pk.area_cm2 <= 0 or pk.depth_mm <= 0:
            continue
        d = pocket_cutter_mm(pk, cutter)
        vol = pk.area_cm2 * pk.depth_mm / 10.0
        vol_used = min(vol, removal_cm3)
        removal_cm3 -= vol_used
        rate = roughing_rate(cut, machine, d)["effective_cm3_min"]
        perim = pk.perimeter_mm if pk.perimeter_mm else 4.0 * math.sqrt(pk.area_cm2 * 100.0)
        wall_cm2 = perim * pk.depth_mm / 100.0
        passes = math.ceil(pk.depth_mm / (1.5 * d))
        rpm = rpm_for_surface_speed(cut.vc_finish, d, machine.max_rpm)
        feed = table_feed_mm_min(rpm, 0.6 * cut.fz_rough_per_mm * d, cut.flutes)
        wall_min = perim * passes / max(feed * machine.finish_efficiency, 1.0) * tol_factor
        floor_rate = finishing_rate_cm2_min(cut, machine, d, machine.flat_stepover_ratio) / req["flat_mult"]
        floor_min = pk.area_cm2 / max(floor_rate, 0.1) * tol_factor
        rough_min_p = vol_used / max(rate, 0.1)
        pocket_rough_min += rough_min_p
        pocket_finish_min += wall_min + floor_min
        finish_area_cm2 = max(finish_area_cm2 - pk.area_cm2 - wall_cm2, 0.0)
        if planar_left is not None:
            planar_left = max(planar_left - pk.area_cm2 - wall_cm2, 0.0)
        tool_min[("end mill", d, "")] = tool_min.get(("end mill", d, ""), 0.0) + rough_min_p + wall_min + floor_min
        pocket_reports.append({"cutter_mm": d, "volume_cm3": round(vol_used, 3), "wall_passes": passes,
                               "rough_min": round(rough_min_p, 4), "finish_min": round(wall_min + floor_min, 4),
                               "cutter_from_corner_radius": bool(pk.min_corner_radius_mm)})
        if not pk.min_corner_radius_mm:
            assumptions.append("A pocket has no corner radius: the general roughing cutter was assumed.")
        if not pk.perimeter_mm:
            assumptions.append("A pocket has no perimeter: estimated as a square of the same floor area.")

    rough_min = removal_cm3 / max(rough["effective_cm3_min"], 0.1)

    if planar_left is None:
        flat_cm2 = 0.0
        assumptions.append("Flat vs curved area unknown (no exact B-rep): all surface finished as curved.")
    else:
        flat_cm2 = min(planar_left, finish_area_cm2)
    curved_cm2 = finish_area_cm2 - flat_cm2
    general_finish_min = (flat_cm2 / max(flat_rate, 0.1) + curved_cm2 / max(finish_rate, 0.1)) * tol_factor
    finish_min = general_finish_min + pocket_finish_min + dimension_finish_min
    if features.surface_roughness_ra_um:
        assumptions.append(f"Ra {features.surface_roughness_ra_um:g} um requirement applied to finishing "
                           "(cusp-height stepover on curved area; judgement multiplier on flat area).")

    tool_min[("end mill", cutter, "")] = tool_min.get(("end mill", cutter, ""), 0.0) + rough_min
    tool_min[("end mill", 10.0, "")] = tool_min.get(("end mill", 10.0, ""), 0.0) + general_finish_min + dimension_finish_min
    for r in hole_reports:
        for u in r["tool_seconds"]:
            key = (u["kind"], u["diameter_mm"], u["thread"])
            tool_min[key] = tool_min.get(key, 0.0) + u["seconds"] / 60.0

    tools: Set[str] = {f"rough end mill Ø{cutter:g}", "finish end mill Ø10"}
    for r in pocket_reports:
        tools.add(f"pocket end mill Ø{r['cutter_mm']:g}")
    for r in hole_reports:
        tools.update(r["tools"])
    tool_change_min = len(tools) * machine.tool_change_s / 60.0

    holes_min = holes_s / 60.0
    overhead_min = machine.face_overhead_min * (features.face_count or 0)
    rough_total_min = rough_min + pocket_rough_min
    total = rough_total_min + holes_min + finish_min + tool_change_min + overhead_min
    lines = [
        {"name": "Roughing", "minutes": round(rough_total_min, 4),
         "basis": f"{removal_cm3:.1f} cm3 at {rough['effective_cm3_min']:.1f} cm3/min "
                  f"(limited by {rough['limited_by']}, {cutter:g} mm cutter)"
                  + (f" + {len(pocket_reports)} pocket(s) with their own cutters" if pocket_reports else "")},
        {"name": "Holes", "minutes": round(holes_min, 4), "basis": f"{len(hole_reports)} hole(s), each timed from diameter and depth"},
        {"name": "Finishing", "minutes": round(finish_min, 4),
         "basis": f"{flat_cm2:.1f} cm2 flat at {flat_rate:.1f} cm2/min + {curved_cm2:.1f} cm2 curved at "
                  f"{finish_rate:.1f} cm2/min, tolerance x{tol_factor:g}"
                  + (f" + pocket walls/floors {pocket_finish_min:.2f} min" if pocket_reports else "")},
        {"name": "Tool changes", "minutes": round(tool_change_min, 4), "basis": f"{len(tools)} distinct tools"},
    ]
    if overhead_min > 0:
        lines.append({"name": "Feature overhead", "minutes": round(overhead_min, 4),
                      "basis": f"{features.face_count} faces x {machine.face_overhead_min:g} min"})
    tool_uses = [{"kind": k, "diameter_mm": dm, "thread": th, "minutes": round(m, 4)}
                 for (k, dm, th), m in sorted(tool_min.items()) if m > 0]
    classes = {"precision": 0, "tight": 0}
    for r in hole_reports:
        if r["process"] == "ream":
            classes["precision"] += 1
        elif r["process"] in ("bore", "secondary"):
            classes["tight"] += 1
    for r in dimension_reports:
        if r["factor"] >= 2.0:
            classes["tight"] += 1
        elif r["factor"] > 1.0:
            classes["precision"] += 1
    result = {
        "tolerance_scope": features.tolerance_scope,
        "tolerance_classes": classes,
        "model_version": MODEL_VERSION,
        "total_min": round(total, 4),
        "lines": lines,
        "tools": sorted(tools),
        "tool_uses": tool_uses,
        "holes": hole_reports,
        "pockets": pocket_reports,
        "dimensions": dimension_reports,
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
    result["confidence"] = confidence_range(total, confidence)
    return result


def confidence_range(total_min: float, confidence: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Time range from the calibration's measured out-of-sample error, or an honest 'unknown'.

    Never invents a band: with no calibration there is no number to give.
    """
    if not confidence or not confidence.get("band_pct"):
        return {"calibrated": False, "note": "Not calibrated against real machining times: no error range can be stated."}
    band = float(confidence["band_pct"]) / 100.0
    return {
        "calibrated": True,
        "band_pct": float(confidence["band_pct"]),
        "low_min": round(total_min / (1.0 + band), 4),
        "high_min": round(total_min * (1.0 + band), 4),
        "n_samples": confidence.get("n_samples"),
        "basis": confidence.get("basis", "calibration"),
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
    # Out-of-sample error from calibration (band_pct, n_samples, basis); empty = uncalibrated.
    confidence: Mapping[str, Any] = field(default_factory=dict)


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
    conf = dict(raw.get("confidence") or {})
    if conf:
        band, n = conf.get("band_pct"), conf.get("n_samples")
        if isinstance(band, bool) or not isinstance(band, (int, float)) or not 1.0 <= band <= 500.0:
            raise ConfigError(f"confidence.band_pct must be a number between 1 and 500, got {band!r}")
        if n is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1):
            raise ConfigError(f"confidence.n_samples must be a positive integer, got {n!r}")
    return ModelConfig(cutting_data=table, machine=machine, source=source,
                       provenance=dict(raw.get("provenance") or {}), confidence=conf)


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
