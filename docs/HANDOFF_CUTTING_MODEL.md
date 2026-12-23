# Handoff: feature-based cutting model (read this first in a new session)

Written so a fresh Claude session, on any account, can continue this work without the old chat.
Nothing here is secret. Do not add customer names, prices from real quotes, tokens or reference PDFs.

## Where the work is

Repo: CADQUOTE (FastAPI + SQLAlchemy + React). Branch `feature/cutting-model-phase1`, commits in order:

| Commit | What |
|---|---|
| `37d51f6`, `6a6b283` | Feature cycle model, calibration fitter, cited-data config |
| `7c0cbed` | Manufacturer data file + chip-thickness cutting force (kc1, mc) |
| `5418f5d` | Flat vs curved finishing; new column `geometry_analyses.planar_area_cm2` (migration `20261224_0030`) |
| `664d448`, `0f28ccc` | Phases 2 and 3, tool-list costing, scrap, confidence; model switched ON with a floor |
| `74a8bd9` | Tolerance per feature (hole process from ISO 286 band), Ra baseline 3.2 |
| `bc07213` | Inspection and lead time follow per-feature tolerances |

Not pushed or merged anywhere by Claude. The owner pushes from their own terminal to their fork.

## Code map (all `backend/app/services/`, standard library only)

- `cutting.py`: the model. `estimate_cycle()` returns time lines, tool list (`tool_uses`), holes, pockets, dimensions, confidence.
- `requirements.py`: per-feature requirements. Only entries with `confirmed: true` change a price.
- `tooling.py`: CSV tool catalogue, tool selection, tool-list costing.
- `scrap.py`: scrap probability and cost (judgement coefficients, `blend_with_history` for real data).
- `calibration.py`: weighted fit of efficiencies from timed parts, leave-one-out error, CLI.
- `pricing.py`: integration (search `feature_model`, `tool_list`, `scrap`, `feature_tolerance_burden`).
- Data: `backend/data/` (`cutting_model.manufacturer_research.json`, `calibration_template.csv`, `tool_catalog_template.csv`).
- Rules and caveats in detail: `docs/CUTTING_MODEL.md`.

## Settings (`backend/app/core/config.py`, `.env.example`)

`FEATURE_CYCLE_MODEL` (default `on`), `FEATURE_MODEL_MIN_RATIO` (0.5 floor), `FEATURE_MODEL_CONFIG`,
`TOOL_CATALOG_PATH`, `SCRAP_MODEL` (default `shadow`).

## Verify

```
cd backend
python3 -m unittest tests.test_cutting tests.test_calibration tests.test_phase23
```

109 tests at last run. They need no database or CAD kernel. NOT run anywhere: the STEP/OCP extraction of
`planar_area_cm2`, the Alembic migration, and the full app in Docker. Do those first in an environment that can.

## State of trust (do not overstate)

- Model accuracy against real machining times: **unknown**. On synthetic parts it ran at 0.07 to 0.66 of the
  legacy cycle time. The floor exists only because of that. Do not remove it without real timings.
- Built-in cutting data is typical values; the manufacturer file is copied from a research document and
  every entry is `unverified` (not checked against the catalogue PDFs).
- Judgement numbers, to replace with measured ones: the floor (0.5), scrap coefficients, Ra multipliers,
  milled-dimension factors, inspection scaling (1 in 8), flat/curved stepover ratios (0.60/0.25).
- ISO 286 widths in `cutting.py` were typed from memory of the standard; check against a licensed copy.
- Scrap `on` stacks on the existing 5 to 20 % risk factor; check the combined effect before enabling.

## Open work, in rough priority

1. Real data: timed parts (STEP, material, qty, tolerance, finish, real minutes, machine rate, quoted price),
   a tool catalogue CSV, logged scrap. Then calibrate (`python -m app.services.calibration`).
2. Pocket/slot extraction from the B-rep (today pockets arrive as confirmed requirements). Needs OCP.
3. Toolpath generation for machining time (OpenCAMLib via `pip install opencamlib`, LGPL 2.1; or FreeCAD CAM
   headless, wrapped by `ocp-freecad-cam`). Needs an environment that can install packages and build the
   Docker image. Check wheel availability for the Linux/Python version used by `backend/Dockerfile` first.
   Neither knows the shop's fixturing; use output as a time estimate, not a program.
4. Drawing reading: suggestions only, a person confirms, then `requirements.py` takes over. Needs 30 to 50
   labelled drawings, a PDF/DXF/OCR or vision-model choice, and a decision on sending drawings to an outside service.
5. CAM programming time: still the legacy formula; `feature_operation_count` is reported for fitting to real hours.
6. A screen to enter per-feature tolerances; today they come only through `feature_requirements`.
7. Material and finish compatibility checks (the engine prices anodizing on stainless and brass).

## Working rules the owner set

Confirm before migrations, API contract or business-logic changes. Never present unvalidated numbers as verified.
Commit messages and PR text end with the attribution line the organisation requires. Do not run `git remote`
changes, `curl`/`wget`, or touch `.env`, keys or `~/.ssh` unless the owner's settings allow it.
