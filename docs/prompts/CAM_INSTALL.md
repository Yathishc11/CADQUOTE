# Prompt: install a CAM engine and build the toolpath estimator (run on the other system)

Paste everything below the line into a new Claude Code session opened on a machine that can install
packages and build Docker images, with this repo cloned. Before starting, follow `docs/SPLIT_WORKFLOW.md`.

---

You are continuing work on the CADQUOTE repository. First read `docs/HANDOFF_CUTTING_MODEL.md`,
`docs/CUTTING_MODEL.md` and `docs/SPLIT_WORKFLOW.md`. Work on a NEW branch from `feature/cutting-model-phase1`
named `feature/cam-toolpath`. Never push to `main`, never force-push. Another session works on the logic
branch at the same time; do not edit `backend/app/services/cutting.py`, `scrap.py`, `requirements.py`
or `pricing.py` except where this brief says so.

## Goal
Estimate machining time from generated toolpaths instead of only analytical removal rates, and validate the
untested B-rep pocket extractor. Output is an estimate used to price, not a program to run on a machine.

## Part A: environment
1. Python 3.11 is what `backend/Dockerfile` uses. Check which Python versions have published wheels for
   `opencamlib` (PyPI files page) on Linux x86_64 AND aarch64. Install it in a venv: `pip install opencamlib`.
   Licence is LGPL 2.1; record the exact licence text version found in the installed package.
2. Prove it works: import `ocl`, build a small `STLSurf` from a cube, run a `Waterline` and a `PathDropCutter`
   with a `CylCutter`, print loop and point counts.
3. If the wheel is missing for the Docker Python, either pin a Python that has one, or build from source in the
   Dockerfile; say which and why. Do not change production Python without telling me.
4. Also confirm `cadquery-ocp` and `cascadio` import, since STEP analysis needs them.
5. FreeCAD CAM is the fallback only if OpenCAMLib cannot give usable roughing: report why before switching,
   including image size growth and licence.

## Part B: validate what is already written but never run against real files
Use at least 10 real STEP files covering: a plain block, a pocketed part, a part with holes, a part with a boss,
a thin-walled part, a part with sharp inside corners. Put them OUTSIDE the repo (never commit customer files).
1. Run `python -m unittest tests.test_cutting tests.test_calibration tests.test_phase23 tests.test_pockets`.
2. Run `analyze_step_brep()` on each file. Check `planar_area_mm2` against the sum of planar face areas you compute
   independently, and check `pockets` (from `_extract_pockets` in `backend/app/services/brep.py`) by eye against the
   model. Report per file: pockets found, pockets a person sees, false positives, misses. The extractor was written
   without a CAD kernel; expect bugs, fix them, add a regression test for each using the face-graph style in
   `tests/test_pockets.py`.
3. Run the Alembic migrations `20261224_0030` and `20261224_0031` on a COPY of a database, then downgrade and upgrade again.
4. Only when step 2 is clean, tell me; I decide whether to set `USE_BREP_POCKETS=true`.

## Part C: build `backend/app/services/toolpath.py`
Contract (keep this signature; tests and pricing will call it):

```python
def estimate_toolpath(mesh_path: str, stock_bbox_mm: tuple[float, float, float], cutter_mm: float,
                      feed_mm_min: float, rapid_mm_min: float, stepover_ratio: float = 0.45,
                      stepdown_mm: float | None = None, finish_stepover_ratio: float = 0.25) -> dict:
    """returns {"roughing_length_mm", "finishing_length_mm", "rapid_length_mm", "cutting_min",
                "operation_count", "engine": "opencamlib", "warnings": [...]}"""
```
Rules:
- Roughing: z-level waterline loops from stock top down to the part, offset by the cutter, with stepover
  between concentric loops, minus air. Finishing: waterline on steep faces, drop-cutter raster on shallow faces.
- Everything in millimetres; check the STL scale; reject (warn) meshes that are not watertight.
- Hard limits: stop and warn if it runs longer than 60 s or produces more than 5 million points.
- No network, no global state, deterministic.
- Tests (put them in `backend/tests/test_toolpath.py`, skip with a clear message if `ocl` is not installed):
  a) a 40x40x10 block stock 40x40x20 removing the top 10 mm: roughing length within 10 % of the analytical
     figure (area / stepover x layers);
  b) a part with a 20x10x8 pocket: more roughing length than the same block without it;
  c) a cutter larger than the pocket corner radius reports a warning;
  d) the result is identical on two runs.
- Then add `TOOLPATH_ENGINE: str = "off"` (off | shadow) to `backend/app/core/config.py` and, in shadow mode only,
  report the toolpath minutes beside the analytical figure in `details.feature_model.toolpath`. Never change a price.

## Part D: fixturing (design only, do not price yet)
Write `docs/FIXTURING.md` proposing how the toolpath estimator should account for workholding:
the clamp zone cannot be cut, the stock needs extra length to be held, each re-clamp adds a setup, the fixture
type (vise, soft jaws, fixture plate, vacuum, 4th axis) sets setup time and cost, and which features are
unreachable in one clamping. Say what input a person would have to give and what could be inferred from the B-rep.

## Finish
Follow `docs/SPLIT_WORKFLOW.md` "Before you leave a side". Report: wheels found, versions, what worked, what did
not, the Part B table, test results, and every number you could not verify.
