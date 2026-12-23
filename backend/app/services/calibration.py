"""Fit the feature-based cycle model to real machining times.

The model in cutting.py is physics with three calibration knobs that no handbook
can supply, because they describe THIS shop and THIS toolpath style:

    toolpath_efficiency  share of the ideal removal rate achieved when roughing
    finish_efficiency    the same for finishing passes
    face_overhead_min    minutes of toolpath overhead per B-rep face

Given parts with a real machining time, the model is linear in the reciprocals
of those knobs:

    actual  ~  R * (1 + a) + F * (1 + b) + c * N + H + T
               R, F  roughing / finishing minutes at 100 % efficiency
               N     face count          H, T  hole and tool-change minutes

with a = 1/eff_rough - 1 >= 0, b = 1/eff_finish - 1 >= 0 and c >= 0 (efficiency
cannot exceed 100 %, overhead cannot be negative). This is solved by weighted
non-negative least squares on RELATIVE error, so a 2-minute part and a 200-minute
part count equally. A knob the sample cannot identify (its term is under 3 % of
the typical time) keeps its current value instead of being fitted to noise.

This is calibration, not machine learning. It needs about ten timed parts, it is
fully explainable, and it is the right first step. See docs/CUTTING_MODEL.md for
when ML becomes worthwhile (hundreds of timed jobs).

Usage:
    python -m app.services.calibration samples.csv --out model_config.json
    (CSV columns: see SAMPLE_COLUMNS and backend/data/calibration_template.csv)
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.cutting import (
    DEFAULT_CONFIG,
    ConfigError,
    Hole,
    ModelConfig,
    PartFeatures,
    estimate_cycle,
    get_config,
)

MIN_SAMPLES = 6
IDENTIFIABLE_SHARE = 0.03   # a term under 3 % of the typical time cannot be fitted
EFFICIENCY_FLOOR = 0.02

SAMPLE_COLUMNS = (
    "part_id", "material", "volume_cm3", "surface_area_cm2", "bbox_x_cm", "bbox_y_cm", "bbox_z_cm",
    "face_count", "tolerance_tier", "holes", "actual_min",
)


class CalibrationError(ValueError):
    """The samples cannot be used to fit the model."""


@dataclass(frozen=True)
class Sample:
    part_id: str
    material: str
    features: PartFeatures
    tolerance_tier: str
    actual_min: float


@dataclass(frozen=True)
class FitResult:
    toolpath_efficiency: float
    finish_efficiency: float
    face_overhead_min: float
    fitted: Tuple[str, ...]          # which knobs the data could identify
    before: Dict[str, float]
    after: Dict[str, float]
    rows: Tuple[Dict[str, Any], ...]
    notes: Tuple[str, ...]
    config: ModelConfig
    loo: Optional[Dict[str, float]] = None  # leave-one-out (out-of-sample) error, when enough parts


# --- Reading samples ---------------------------------------------------------

def _parse_holes(text: str, where: str) -> Tuple[Hole, ...]:
    holes: List[Hole] = []
    for token in filter(None, (t.strip() for t in (text or "").split(";"))):
        try:
            diameter, _, depth = token.lower().partition("x")
            holes.append(Hole(float(diameter), float(depth) if depth.strip() else None))
        except ValueError as exc:
            raise CalibrationError(f"{where}: bad hole {token!r}; use 'diameter x depth', e.g. 6.8x15") from exc
    return tuple(holes)


def read_samples(path: str) -> List[Sample]:
    samples: List[Sample] = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in SAMPLE_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise CalibrationError(f"CSV is missing column(s): {', '.join(missing)}")
        for n, row in enumerate(reader, start=2):
            where = f"line {n}"
            try:
                actual = float(row["actual_min"])
                feats = PartFeatures(
                    volume_cm3=float(row["volume_cm3"]),
                    surface_area_cm2=float(row["surface_area_cm2"]),
                    bbox_cm=(float(row["bbox_x_cm"]), float(row["bbox_y_cm"]), float(row["bbox_z_cm"])),
                    holes=_parse_holes(row["holes"], where),
                    face_count=int(float(row["face_count"])) if (row["face_count"] or "").strip() else None,
                    planar_area_cm2=(float(row["planar_area_cm2"]) if (row.get("planar_area_cm2") or "").strip() else None),
                )
            except (TypeError, ValueError) as exc:
                if isinstance(exc, CalibrationError):
                    raise
                raise CalibrationError(f"{where}: {exc}") from exc
            if not math.isfinite(actual) or actual <= 0:
                raise CalibrationError(f"{where}: actual_min must be a positive number")
            samples.append(Sample(row["part_id"] or where, row["material"].strip().lower(), feats,
                                  (row["tolerance_tier"] or "general").strip().lower(), actual))
    return samples


# --- Fitting -----------------------------------------------------------------

def _unit_components(sample: Sample, config: ModelConfig) -> Dict[str, float]:
    """Roughing and finishing minutes at 100 % efficiency, plus fixed minutes at current settings."""
    unit = replace(config.machine, toolpath_efficiency=1.0, finish_efficiency=1.0, face_overhead_min=0.0)
    ideal = {l["name"]: l["minutes"] for l in estimate_cycle(
        sample.features, sample.material, unit, sample.tolerance_tier, data=config.cutting_data)["lines"]}
    now = {l["name"]: l["minutes"] for l in estimate_cycle(
        sample.features, sample.material, replace(config.machine, face_overhead_min=0.0),
        sample.tolerance_tier, data=config.cutting_data)["lines"]}
    return {
        "R": ideal["Roughing"],
        "F": ideal["Finishing"],
        "N": float(sample.features.face_count or 0),
        "fixed": now["Holes"] + now["Tool changes"],
    }


def _solve(matrix: List[List[float]], rhs: List[float]) -> Optional[List[float]]:
    """Gaussian elimination with partial pivoting; None if singular."""
    n = len(rhs)
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(col + 1, n):
            f = a[r][col] / a[col][col]
            for c in range(col, n + 1):
                a[r][c] -= f * a[col][c]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (a[i][n] - sum(a[i][j] * x[j] for j in range(i + 1, n))) / a[i][i]
    return x


def _nnls(columns: List[List[float]], y: List[float], w: List[float]) -> List[float]:
    """Weighted non-negative least squares over a handful of columns (exact, by subset search)."""
    k = len(columns)
    best: Tuple[float, List[float]] = (math.inf, [0.0] * k)
    for size in range(k, 0, -1):
        for subset in combinations(range(k), size):
            cols = [columns[j] for j in subset]
            gram = [[sum(w[i] ** 2 * ca[i] * cb[i] for i in range(len(y))) for cb in cols] for ca in cols]
            rhs = [sum(w[i] ** 2 * ca[i] * y[i] for i in range(len(y))) for ca in cols]
            sol = _solve(gram, rhs)
            if sol is None or any(v < 0 for v in sol):
                continue
            x = [0.0] * k
            for j, v in zip(subset, sol):
                x[j] = v
            sse = sum((w[i] * (sum(x[j] * columns[j][i] for j in range(k)) - y[i])) ** 2 for i in range(len(y)))
            if sse < best[0]:
                best = (sse, x)
    return best[1]


def _metrics(pred: Sequence[float], actual: Sequence[float]) -> Dict[str, float]:
    ratios = sorted(p / a for p, a in zip(pred, actual))
    errors = sorted(abs(p - a) / a for p, a in zip(pred, actual))
    n = len(ratios)
    return {
        "mape_pct": round(100.0 * sum(errors) / n, 1),
        "median_ratio": round(ratios[n // 2] if n % 2 else 0.5 * (ratios[n // 2 - 1] + ratios[n // 2]), 3),
        "within_25_pct": round(100.0 * sum(e <= 0.25 for e in errors) / n, 0),
        "within_40_pct": round(100.0 * sum(e <= 0.40 for e in errors) / n, 0),
        "p90_abs_error_pct": round(100.0 * errors[min(n - 1, int(math.ceil(0.9 * n)) - 1)], 1),
    }


def _predict(samples: Sequence[Sample], config: ModelConfig) -> List[float]:
    return [
        estimate_cycle(s.features, s.material, config.machine, s.tolerance_tier, data=config.cutting_data)["total_min"]
        for s in samples
    ]


def _leave_one_out(samples: Sequence[Sample], base: ModelConfig) -> Optional[Dict[str, float]]:
    """Refit without each part in turn and predict it: an honest out-of-sample error.

    Needs one more part than the fit does; otherwise there is nothing to hold back.
    """
    if len(samples) < MIN_SAMPLES + 1:
        return None
    errors: List[float] = []
    for i, held in enumerate(samples):
        rest = [s for j, s in enumerate(samples) if j != i]
        cfg = fit(rest, base, _check=False).config
        pred = _predict([held], cfg)[0]
        errors.append(abs(pred - held.actual_min) / held.actual_min)
    errors.sort()
    n = len(errors)
    p80 = errors[min(n - 1, int(math.ceil(0.8 * n)) - 1)]
    return {"n": n, "median_abs_error_pct": round(100.0 * errors[n // 2], 1),
            "p80_abs_error_pct": round(100.0 * p80, 1), "max_abs_error_pct": round(100.0 * errors[-1], 1)}


def fit(samples: Sequence[Sample], base: ModelConfig = DEFAULT_CONFIG, _check: bool = True) -> FitResult:
    if len(samples) < MIN_SAMPLES:
        raise CalibrationError(f"need at least {MIN_SAMPLES} timed parts to fit three parameters; got {len(samples)}")
    actual = [s.actual_min for s in samples]
    weights = [1.0 / a for a in actual]
    notes: List[str] = []

    before = _metrics(_predict(samples, base), actual)
    machine = base.machine
    fitted: Tuple[str, ...] = ()

    # The hole and tool-change minutes depend (slightly, for very large bores) on the
    # roughing efficiency, so alternate a few times until the parameters settle.
    for _ in range(4):
        cfg = replace(base, machine=machine)
        comps = [_unit_components(s, cfg) for s in samples]
        mean_actual = sum(actual) / len(actual)
        share = {
            "rough": sum(c["R"] for c in comps) / len(comps) / mean_actual,
            "finish": sum(c["F"] for c in comps) / len(comps) / mean_actual,
        }
        has_faces = any(c["N"] > 0 for c in comps)
        active = [k for k, ok in (("rough", share["rough"] >= IDENTIFIABLE_SHARE),
                                  ("finish", share["finish"] >= IDENTIFIABLE_SHARE),
                                  ("faces", has_faces)) if ok]
        # Contribution of knobs we are not fitting stays at its current value.
        prior = {"rough": 1.0 / machine.toolpath_efficiency - 1.0, "finish": 1.0 / machine.finish_efficiency - 1.0,
                 "faces": machine.face_overhead_min}
        series = {"rough": [c["R"] for c in comps], "finish": [c["F"] for c in comps], "faces": [c["N"] for c in comps]}
        y: List[float] = []
        for i, c in enumerate(comps):
            base_pred = c["fixed"] + c["R"] + c["F"]            # both ideal terms at 100 % efficiency
            for knob in ("rough", "finish", "faces"):
                if knob not in active:
                    base_pred += prior[knob] * series[knob][i]
            y.append(actual[i] - base_pred)
        solution = _nnls([series[k] for k in active], y, weights) if active else []
        values = dict(prior)
        values.update(dict(zip(active, solution)))
        machine = replace(
            machine,
            toolpath_efficiency=max(EFFICIENCY_FLOOR, 1.0 / (1.0 + values["rough"])),
            finish_efficiency=max(EFFICIENCY_FLOOR, 1.0 / (1.0 + values["finish"])),
            face_overhead_min=values["faces"],
        )
        fitted = tuple(active)

    for knob, label in (("rough", "roughing"), ("finish", "finishing"), ("faces", "face overhead")):
        if knob not in fitted:
            notes.append(f"Not enough {label} time in these parts to fit it; the current value was kept.")
    if "rough" in fitted and machine.toolpath_efficiency >= 0.999:
        notes.append("Roughing fitted at 100 %: these parts ran as fast as the ideal removal rate. "
                     "Check the cutting data and the actual times.")
    if "finish" in fitted and machine.finish_efficiency >= 0.999:
        notes.append("Finishing fitted at 100 %: check the cutting data and the actual times.")

    result_cfg = replace(base, machine=machine, source="calibration")
    after_pred = _predict(samples, result_cfg)
    after = _metrics(after_pred, actual)
    before_pred = _predict(samples, base)
    rows = tuple(
        {"part_id": s.part_id, "actual_min": s.actual_min, "before_min": round(b, 2), "after_min": round(a, 2),
         "after_ratio": round(a / s.actual_min, 2)}
        for s, b, a in zip(samples, before_pred, after_pred)
    )
    loo = _leave_one_out(samples, base) if _check else None
    if _check and loo is None:
        notes.append(f"Fewer than {MIN_SAMPLES + 1} parts: no out-of-sample error can be measured, so "
                     "no confidence range is written.")
    return FitResult(machine.toolpath_efficiency, machine.finish_efficiency, machine.face_overhead_min,
                     fitted, before, after, rows, tuple(notes), result_cfg, loo)


def to_config_json(result: FitResult, n_samples: int, base: ModelConfig = DEFAULT_CONFIG) -> Dict[str, Any]:
    """The fitted model as a config file the backend can load (FEATURE_MODEL_CONFIG)."""
    m = result.config.machine
    out: Dict[str, Any] = {
        "version": 1,
        "provenance": {
            "method": "weighted non-negative least squares on relative error",
            "n_samples": n_samples,
            "fitted_parameters": list(result.fitted),
            "mape_pct_before": result.before["mape_pct"],
            "mape_pct_after": result.after["mape_pct"],
            "p90_abs_error_pct": result.after["p90_abs_error_pct"],
            "within_25_pct": result.after["within_25_pct"],
            "caveat": "in-sample error on the calibration parts; real error on new parts will be larger",
        },
        "machine": {
            "spindle_kw": m.spindle_kw, "drive_efficiency": m.drive_efficiency, "max_rpm": m.max_rpm,
            "rapid_mm_min": m.rapid_mm_min, "tool_change_s": m.tool_change_s,
            "toolpath_efficiency": round(m.toolpath_efficiency, 4), "finish_efficiency": round(m.finish_efficiency, 4),
            "face_overhead_min": round(m.face_overhead_min, 4),
            "flat_stepover_ratio": m.flat_stepover_ratio, "curved_stepover_ratio": m.curved_stepover_ratio,
        },
    }
    if result.loo:
        out["confidence"] = {
            "band_pct": max(1.0, result.loo["p80_abs_error_pct"]),
            "n_samples": n_samples,
            "basis": f"leave-one-out p80 absolute error over {int(result.loo['n'])} parts",
            "median_abs_error_pct": result.loo["median_abs_error_pct"],
            "max_abs_error_pct": result.loo["max_abs_error_pct"],
        }
    if base.source != DEFAULT_CONFIG.source:
        out["cutting_data"] = {
            k: {"vc_rough": v.vc_rough, "vc_finish": v.vc_finish, "fz_rough_per_mm": v.fz_rough_per_mm,
                "vc_drill": v.vc_drill, "fn_drill_per_mm": v.fn_drill_per_mm, "kc": v.kc, "flutes": v.flutes,
                "source": v.source, "status": v.status,
                **({"kc1": v.kc1, "mc": v.mc} if v.kc1 is not None and v.mc is not None else {})}
            for k, v in base.cutting_data.items()
        }
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Fit the feature cycle model to real machining times.")
    ap.add_argument("samples", help="CSV of timed parts (see backend/data/calibration_template.csv)")
    ap.add_argument("--out", help="write the fitted config JSON here")
    ap.add_argument("--base", help="start from this existing config instead of the built-in defaults")
    args = ap.parse_args(argv)
    try:
        samples = read_samples(args.samples)
        result = fit(samples, get_config(args.base) if args.base else DEFAULT_CONFIG)
    except (CalibrationError, ConfigError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"{'part':24s} {'actual':>8s} {'before':>8s} {'after':>8s} {'after/actual':>12s}")
    for r in result.rows:
        print(f"{r['part_id'][:24]:24s} {r['actual_min']:8.1f} {r['before_min']:8.1f} {r['after_min']:8.1f} {r['after_ratio']:12.2f}")
    print(f"\nfitted: {', '.join(result.fitted) or 'nothing'}")
    print(f"toolpath_efficiency {result.toolpath_efficiency:.3f}  finish_efficiency {result.finish_efficiency:.3f}  "
          f"face_overhead_min {result.face_overhead_min:.4f}")
    print(f"error before: {result.before}\nerror after:  {result.after}")
    for note in result.notes:
        print("note:", note)
    print("caveat: error after is measured on the same parts used to fit; hold some parts back to check.")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(to_config_json(result, len(samples), get_config(args.base) if args.base else DEFAULT_CONFIG), fh, indent=2)
        print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
