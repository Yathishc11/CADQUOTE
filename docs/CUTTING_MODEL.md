# Feature-based cycle-time model (experimental)

`backend/app/services/cutting.py` times each machined feature from cutting
mechanics instead of from blended rates. `calibration.py` fits it to real
machining times. It is **experimental, off by default, and not validated against
real machining times**. Read "Status" before using it.

## Why

The legacy engine (`PricingEngine.calculate_price`) estimates machining time
from one blended removal-rate band per material, one finishing rate, and a
face-count power law, fitted to a small set of benchmark parts. Examples of what
that cannot express:

- the B-rep measures each hole's depth, but pricing only used its diameter;
- a ±0.01 mm tolerance multiplied the **whole** part's machining time by 2.0,
  including roughing, which tolerance does not affect;
- a hole's volume was charged as roughing and again as drilling;
- tool changes were a rough count, not the tools the part needs.

## What it does

For one part it returns roughing, holes, finishing, tool-change and (once
calibrated) per-face overhead time, with a per-hole operation list (spot, drill,
pecks, tap, ream, bore) and the tool list.

| Quantity | Formula |
|---|---|
| Spindle speed | `RPM = 1000·Vc / (π·D)`, capped at the machine's max RPM |
| Table feed | `feed = RPM · fz · flutes` |
| Removal rate | `MRR = ae · ap · feed`, then capped by spindle power: `MRR = 60·P / kc` |
| Drilling | `time = (depth + 0.3·D) / (RPM · fn)`; pecks above 3×D |
| Tapping | `time = 2·thread depth / (RPM · pitch)`; thread inferred from tap-drill diameter |
| Roughing time | `(box − part − hole volume) / (MRR · toolpath efficiency)` |
| Finishing time | `(area − hole walls) / (stepover · feed · efficiency) × tolerance factor` |

Tolerance (`precision` ×1.35, `tight` ×2.0) scales **finishing and holes only**
(precision adds reaming, tight adds reaming and a finish bore).

## Sources, and what they do not cover

The speed, feed and MRR formulas are standard and were checked against the
worked examples on CNC Cookbook:

- <https://www.cnccookbook.com/cutting-speed-formulas-lesson-6-and-their-11-pitfalls/>
- <https://www.cnccookbook.com/material-removal-rate-optimizing-mrr-for-bigger-profits/>

`tests/test_cutting.py` reproduces their examples (800 SFM on 0.5 in = 6112 RPM;
6112 RPM, 0.001 in, 4 flutes = 24.448 IPM). CNC Cookbook calls these formulas
"idealized". It publishes **no specific-cutting-force table, no titanium data and
no complete surface-speed table** (its charts are images and its calculators are
paid products, so none of that is copied here).

The per-material values built into `CUTTING_DATA` (surface speed, chip load,
`kc`) are **typical carbide starting values of the kind published in tool-maker
catalogues. They are not from CNC Cookbook and have not been verified for this
shop's tools or machines.** Replace them with catalogue data using the config
file below, which records the source and page of every value.

## Turning it on

Set in the backend environment (`.env` is read by docker compose):

```
FEATURE_CYCLE_MODEL=shadow
FEATURE_MODEL_CONFIG=/app/data/cutting_model.json   # optional
```

| `FEATURE_CYCLE_MODEL` | Effect |
|---|---|
| `off` (default) | Nothing changes. |
| `shadow` | The price is unchanged. `details.feature_model` is added to each priced quote with the breakdown, `legacy_base_cycle_min` and `ratio_to_legacy`. |
| `on` | Machining time comes from the feature model (milling only; turning stays legacy) and the legacy whole-part tolerance multiplier is dropped. |

If `FEATURE_MODEL_CONFIG` is set but the file is missing or invalid, the error is
logged and reported in `details.feature_model.error`, and the **legacy** cycle
time is used. It never silently prices with default values.

## Cutting data from a catalogue: `cutting_model.example.json`

Copy `backend/data/cutting_model.example.json`, put your catalogue values in, and
fill in `source` (catalogue, edition, page) and `status`. `status` is
`unverified` until someone has checked the figure against the source. Both are
echoed in every price's `feature_model.calibration`, so a number can always be
traced to where it came from.

## Manufacturer research data: `cutting_model.manufacturer_research.json`

`backend/data/cutting_model.manufacturer_research.json` holds candidate cutting data for
aluminium, steel, stainless and titanium, copied from a research document that cites
Sandvik (Solid Round Tools 2020, CoroPak 2005.1) and Kennametal (HARVI I TE, KenCut AL,
HP Beyond B21_HP drill) catalogues. Point `FEATURE_MODEL_CONFIG` at it to use it.

* **Status stays `unverified`.** The values were copied from that document; nobody here has
  checked them against the catalogue PDFs. The `source` of each entry says which fields are
  cited and which are still built-in.
* **Ranges:** where a catalogue prints min and max, the minimum is used (conservative). That
  is a choice, not a published start value.
* **Chip-thickness cutting force:** with `kc1` and `mc` present, roughing power uses
  `kc = kc1 * hm^-mc`, `hm = fz * sqrt(ae/D)` instead of one fixed `kc`. Thin chips raise the
  force well above `kc1` (steel about 3,500 N/mm2 against the old fixed 1,700). Wrought
  aluminium has no published `mc`, so it keeps the fixed value. The rake-angle correction is not applied.
* **Mixed editions:** `kc1`/`mc` come from the 2005 CoroPak (the 2019.2 turning tables give
  1,800 rather than 2,000 for austenitic stainless).
* **Gaps:** brass, copper, plastics, aluminium drilling, finishing speeds, flute counts.
* **Effect on estimates:** on the synthetic parts the feature model is still 0.2 to 0.7 times the
  legacy cycle time (it was 0.13 to 0.44). Finishing still dominates (about 65 to 90 %). This does not
  show which model is right; real machining times are needed.

## Finishing: flat versus curved surface

Finishing used to treat all surface as contoured (25 % stepover). The exact B-rep now records
`planar_area_cm2` (total area of planar faces, STEP + OCP only), stored in a new nullable column
`geometry_analyses.planar_area_cm2` (migration `20261224_0030`, additive). Flat area is finished
at `flat_stepover_ratio` (default 0.60 of cutter diameter), the rest at `curved_stepover_ratio`
(0.25). Both are shop-practice defaults, settable in the `machine` block of the config; they are
not catalogue values.

* STL files, and STEP files analysed before this column existed, have no planar area, so all
  surface is finished as curved (the old behaviour) and the result says so in `assumptions`.
  Nothing re-analyses old rows automatically.
* Not yet separated: walls finished by flank milling (one pass covers the whole wall height),
  pockets whose corner radii force small cutters, and 3D contouring with a ball cutter.
* Effect, on synthetic parts with an invented 80-100 % planar share: the feature model's finishing
  time roughly halves, so its totals fall to 0.07-0.40 of the legacy cycle time (they were
  0.11-0.66). The gap to the legacy engine WIDENS. That says nothing about which is right: the
  legacy numbers were fitted to quoted prices, which include time this model does not yet
  represent (small cutters in pockets, semi-finish and spring passes). Real machining times decide.

## Phases 2 and 3, tool-list costing and scrap

**Live status.** `FEATURE_CYCLE_MODEL` now defaults to `on`. It is NOT validated against real
machining times. On synthetic parts it ran at 0.07 to 0.66 of the legacy cycle time, so by default a
floor (`FEATURE_MODEL_MIN_RATIO=0.5`) stops it pricing below half the legacy estimate. The result
reports whether the floor was applied (`details.feature_model.floor`). Set the ratio to 0 to remove
the floor, or `FEATURE_CYCLE_MODEL=off` to return to the legacy engine.

**Phase 2: per-feature requirements** (`services/requirements.py`). Hole tolerance (per hole, not
whole-part), explicit threads, pockets (corner radius picks the cutter, which sets roughing and
finishing time) and a surface-roughness requirement (curved-area stepover from cusp height
`s = sqrt(8 R h)`, `h = 4 Ra`; a judgement multiplier on flat area). Only requirements marked
`confirmed: true` change a price; the rest are listed in `requirements_ignored`. Pockets are not yet
extracted from the STEP file: they arrive as confirmed requirements until a B-rep pocket extractor exists.

**Phase 3: confidence** (`services/calibration.py`). Calibration now runs leave-one-out (refit
without each part, predict it) and writes the p80 absolute error as `confidence.band_pct`. Each quote
then carries a low/high cycle-time range. With no calibration there is no range, only a statement
that it is uncalibrated. Needs at least 7 timed parts.

**Tool-list costing** (`services/tooling.py`). Each tool the model uses costs `cutting minutes / tool
life x tool price`, from your CSV catalogue (`TOOL_CATALOG_PATH`, header in
`backend/data/tool_catalog_template.csv`). It replaces the per-hole and complexity guesses; the per-material
base and DFM special tooling stay. A tool missing from the catalogue is charged at the legacy per-hour
wear rate and listed as unpriced. No catalogue = legacy tooling cost. Not modelled: regrinding,
breakage, how life changes with the speed actually run.

**Scrap** (`services/scrap.py`, `SCRAP_MODEL`, default `shadow`). Probability from tolerance tier,
material, thin walls, deep holes, tapped holes in hard material and extra setups; cost =
variable cost x p / (1 - p). Every coefficient is judgement. `blend_with_history` shrinks the model
toward your logged scrap. `on` charges it on top of the existing 5 to 20 % risk factor, which
already covers some scrap, so check the combined effect first.

**CAM programming time.** Still the legacy formula (setups, holes, surface area). Toolpath length
sets cutting time, not programming time; programming follows the number of operations and setups.
The operation count is now reported in `details.cam_programming.feature_operation_count` so it can be
fitted to real programming hours. It does not change the price yet.

## Tolerance, per feature (and what "tight" means)

Part tiers are the labels customers see: **General +/-0.10 mm, Precision +/-0.05 mm, Tight +/-0.01 mm**.
Inside the feature model a tolerance is a number (+/-, mm), set per feature:

* **Holes** choose their process from the tolerance band (2 x +/-) against ISO 286-1 grades at the
  hole's diameter: band at or above IT11 -> drilled; IT7 to IT11 -> reamed; IT6 to IT7 -> finish
  bored; tighter than IT6 -> priced as boring and flagged "needs grinding/honing/jig boring". So +/-0.01
  on a Ø8 hole is reamed (IT7 = 15 um, band 20 um), not bored; on a Ø25 hole the same tolerance needs
  boring (IT7 = 21 um > 20 um). A hole may carry its own `tolerance_mm`, or tier, or inherit the part's.
* **Milled dimensions** carry an area and a +/-: factor 1.0 at +/-0.10 or looser, 1.35 from +/-0.03 to
  +/-0.10, 2.0 below that; tighter than +/-0.01 is flagged. Only that area is slowed.
* **Scope.** With no per-feature tolerances the part tier applies to every feature (as before). Once any
  confirmed hole or dimension tolerance is supplied, the scope becomes "feature": features without their
  own tolerance are priced as general, so the list must include every toleranced feature.
* ISO 286 values were typed from the standard, not checked against a licensed copy. The milling factors
  are judgement.
* **Inspection and lead time** follow the toleranced features once scope is "feature". Reamed holes and milled
  +/-0.03 to 0.10 dimensions count as "precision"; bored holes and tighter milled dimensions count as "tight".
  Each class adds its whole-part uplift (precision x1.5 / +0.5 day, tight x2.5 / +1.5 days) scaled by
  count / 8, capped at that uplift. The 8 is judgement. With no per-feature tolerances the part tier applies as before.

## Surface roughness (Ra)

Ra 3.2 um (standard machined) is the baseline and costs nothing extra; coarser costs nothing less.
Finer Ra: curved area stepover scales by sqrt(Ra / 3.2) (cusp geometry), so Ra 1.6 is x0.71 and Ra 0.8
is x0.50 of the default stepover; flat area takes a x1.15 time multiplier at Ra 1.6 or finer and x1.5 at Ra 0.8
or finer (judgement). Below about Ra 0.8 grinding or polishing is usually needed; that is not yet flagged.

## Calibrating from real machining times

The app already records predicted costing per quote and lets you enter the actual
`machining_time_min`. To fit the model, list timed parts in a CSV (header in
`backend/data/calibration_template.csv`) and run:

```
cd backend
python -m app.services.calibration samples.csv --out data/cutting_model.json
```

It fits three knobs by weighted non-negative least squares on **relative** error:
roughing efficiency, finishing efficiency and per-face overhead. It needs at
least 6 parts, only fits a knob the parts can identify (a term under 3% of the
typical time is left at its current value, and the output says so), and prints
before/after error. The error is **in-sample**: hold some parts back to check.

Holes are written `diameter x depth` separated by semicolons: `6.8x15;6.8x15;9x30`.

## Status

Verified (tests: `python -m unittest tests.test_cutting tests.test_calibration`,
43 tests; and the real pricing engine run locally in every mode):

- formulas reproduce published worked examples;
- the fitter recovers known hidden parameters exactly from exact data, and
  closely from noisy data;
- `off` is byte-identical to before; `shadow` never changes a price; `on`
  applies without double-counting tolerance; a bad config never prices.

**Not verified: accuracy.** On synthetic parts the feature model estimates 2 to 8
times *less* cutting time than the legacy model. That gap is unexplained, not
proof that either is right. Do not use `on` for real quotes until it has been
compared with actual machining times.

### Known weakness: finishing swamps everything

On the test parts, **finishing is 85-97% of the model's time**. The model
finishes every square centimetre with a 10 mm cutter at a 25% stepover. A shop
face-mills flat faces with a large cutter in a fraction of that time, and only
curved faces need a small stepover. Two consequences:

1. absolute times will be too long for prismatic parts until planar and
   contoured area are priced differently;
2. roughing efficiency cannot be fitted from ordinary parts (it is under 3% of the
   time), which the fitter reports rather than hides.

The fix needs the planar-versus-curved split of the surface area from the exact
B-rep (`brep.py` already walks every planar face). Storing it needs a new
database column, so it is deliberately not done yet.

## Where AI and ML fit (and where they do not)

| Approach | Needs | Verdict |
|---|---|---|
| **Calibrated physics** (this) | ~10 timed parts | Do first. Explainable, cheap, already built. |
| **Residual ML**: a model (e.g. gradient boosting) predicting `actual / physics` from features | hundreds of timed jobs | Worth it later. With fewer, it overfits and gives confident wrong numbers. The physics model stays as the baseline and the explanation. |
| **AI reading drawings**: a vision model proposes tolerances, finishes and notes | drawing samples, consent to send customer files to a model provider | Useful as *suggestions a person confirms*, feeding the deterministic model. A language model should never output the price. |
| **Toolpath generation** (OpenCAMLib / FreeCAD CAM) for real path lengths | new dependencies; a runnable build environment | Replaces the efficiency knobs with measured path length. Worth it for freeform surfaces. Not needed for prismatic parts if planar/contoured area is split. |

## References that would improve it most

In order of value: (1) your own timed parts; (2) the tool-maker cutting-data
tables by ISO material group (surface speed, feed per tooth, specific cutting
force) from Sandvik Coromant or Kennametal, with edition and page; (3) the
Machinery's Handbook unit-power tables and drilling/tapping data as a
cross-check. Check each publisher's terms before embedding their figures in a
commercial product, and keep the source PDFs out of the repository.

## Remaining work

- planar vs contoured area from the B-rep (needs OpenCASCADE to test and a migration);
- pocket, slot, boss and turned-feature recognition (same);
- machine specs per machine in the catalog (needs a migration);
- a per-quote confidence range from the calibration error;
- toolpath-length estimates (new dependencies).

## Update: scrap, pockets, complexity (Dec 2026)

**Scrap** (`services/scrap.py`, `SCRAP_MODEL=shadow`). CNC Cookbook publishes only a single default
scrap allowance of 5 % (G-Wizard Estimator) using the same `n / (1 - p)` yield logic; it has no scrap data by job
type. The per-job probability here is therefore judgement, not measurement. Independent risks combine as
`1 - prod(1 - p_i)`: base 1.0 %, tolerance (per-feature classes), material, thin walls, deep holes, tapped holes in
stainless/titanium, extra setups, machine hours, stress release when more than half the stock is removed, and
complexity. The total is multiplied by `1 + 1/sqrt(quantity)` (first-run learning) and capped at 30 %. Fit the
coefficients from logged scrap before turning it on; "on" stacks with the existing 5-20 % risk factor.

**Complexity** is `surface_area^1.5 / volume` (a shape ratio, about 14.7 for a solid cube), normalised to 0..1 over
14..32. It is not a feature count; thin plates read as complex.

**Pockets** (`services/pockets.py`, `brep._extract_pockets`). Closed pockets are found from the face graph. The OCP
adapter has never been run on a real STEP file. Results are stored (`brep_pocket_data`, migration `20261224_0031`)
and reported in `details.feature_model.brep_pockets`; they are priced only when `USE_BREP_POCKETS=true`. Open pockets,
shoulders, slots and 3D pockets are not recognised.

Migrations `20261224_0030` and `20261224_0031` have not been run; test them on a copy first.

### Drilling speeds and feeds (Dec 2026)

Built-in drilling values for steel and titanium were raised using the Seco
Holemaking catalogue 2026.2 start values for Feedmax SD203A/SD205A solid
carbide drills (Ø5-12 mm, median over the material groups), at 60% of Seco's
figure to allow for ordinary machines and coolant:

| Material | Before (vc, fn/D) | Now (vc, fn/D) | Seco median |
|---|---|---|---|
| Steel (SMG P1-P8) | 80 m/min, 0.014 | 114 m/min, 0.019 | 190 m/min, 0.032 |
| Titanium (SMG S11-S13) | 30 m/min, 0.008 | 33 m/min, 0.010 | 55 m/min, 0.017 |

Aluminium and stainless were left unchanged (already within the 60% band; a 60%
figure would have made stainless slower). The 60% factor is a judgement. The
S11-S13 = titanium mapping is confirmed by the catalogue's material-group table
(S12 = TiAl6V4, kc1.1 1500, mc 0.24, which also matches the model's titanium kc1/mc). A Ø10 x 30 mm steel hole drills in
about 2.9 s instead of 5.6 s. Values stay `unverified` until checked against
real hole times. The extracted Seco table is kept outside the repository.

### Tool catalogue: pack size, regrinds, inserts (Dec 2026)

`services/tooling.py` now accepts four optional columns after `status`:
`pack_qty` (pieces in the pack the price is quoted for; the price is the PACK price),
`edges_per_insert`, `regrinds` and `regrind_cost_inr`.

- Solid tool cost per life = (price of one tool + regrinds x regrind price) / (1 + regrinds),
  with `life_min` the life of one grind (every regrind assumed to restore it).
- Insert (`kind=insert`) cost per life = price of one insert / edges; `life_min` is the minutes
  one edge lasts, and `diameter_mm` is the milling-cutter diameter the insert is used in. An
  insert row competes with solid end mills for that cutter size: whichever has the lower
  cost per minute is chosen, and the output line shows `kind: insert`.
- Rows without a tool life are still rejected. Life values built from "typical" knowledge
  rather than shop or manufacturer data must carry `status=unverified` and say so in `source`.

## Tool cost by feature average, and the tool-life ledger (Dec 2026)

**Why.** Pricing each hole or pocket with the single cheapest catalogue tool ties a quote to one
supplier's list price (Seco carbide drills are ~INR 11-14k each). A quote should carry what that
*kind of feature* typically costs to cut.

**How (`TOOL_COST_MODE=average`, the default; `direct` keeps the old behaviour).**
`tooling.average_tool_cost` takes every catalogue tool that could do the use: same kind and ISO
group, diameter within +-20 % (at least +-1 mm), taps by thread, spot drills any size, series rows
by their `dia_min_mm`-`dia_max_mm` range (thread `ANY` for a series-level tap). Each tool's cost per
minute is `(price/pack + regrinds x regrind cost) / (1 + regrinds) / edges / life_min`, so tool
life and the maximum regrind count are inside every number. Each supplier counts once, by the
median of its tools; the suppliers are averaged. Cost of a use = minutes x that average. A line
reports the supplier mix and the min-max range so the spread is visible.

**Ledger (`services/tool_ledger.py`).** `usage_from_tool_list` turns a quote's tool list into
minutes per tool and supplier (an averaged line is split by supplier share); it is stored in the
price details under `tooling.tool_list.usage`. `ToolLedger.forecast()` adds quotes up and, assuming
every quote converts, reports lives consumed, tools / inserts to buy, regrinds to do, cash at
replacement and what the quotes have accrued so far. Persisting the ledger in a table is not done
(it needs a migration); today it is computed from the stored price details or kept in memory.

**Limits.** Misumi "From" prices are the lowest variant of a series and understate larger sizes.
Life and regrind counts are assumptions, `unverified`. Misumi end mill, drill and reamer prices
were not in the pages read, so those categories still rest on Seco and Widia rows.
