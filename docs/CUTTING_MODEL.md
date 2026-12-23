# Feature-based cycle-time model (experimental)

`backend/app/services/cutting.py` times each machined feature from cutting
mechanics instead of from blended rates. It is **experimental, off by default,
and not validated against real machining times**. Read "Status" before using it.

## Why

The legacy engine (`PricingEngine.calculate_price`) estimates machining time
from one blended removal-rate band per material, one finishing rate, and a
face-count power law. Those constants were fitted to a small set of benchmark
parts, so every part is timed by the same few numbers. Examples of what that
cannot express:

- the B-rep measures each hole's depth, but pricing only used its diameter;
- a ±0.01 mm tolerance multiplied the **whole** part's machining time by 2.0,
  including roughing, which tolerance does not affect;
- a hole's volume was charged as roughing and again as drilling;
- tool changes were a rough count, not the tools the part needs.

## What it does

For one part it returns roughing, holes, finishing and tool-change time, with a
per-hole operation list (spot, drill, pecks, tap, ream, bore) and the tool list.

| Quantity | Formula |
|---|---|
| Spindle speed | `RPM = 1000·Vc / (π·D)`, capped at the machine's max RPM |
| Table feed | `feed = RPM · fz · flutes` |
| Removal rate | `MRR = ae · ap · feed`, then capped by spindle power: `MRR = 60·P / kc` |
| Drilling | `time = (depth + 0.3·D) / (RPM · fn)`; pecks above 3×D |
| Tapping | `time = 2·thread depth / (RPM · pitch)`; thread inferred from tap-drill diameter |
| Roughing time | `(box − part − hole volume) / (MRR · toolpath efficiency)` |
| Finishing time | `(area − hole walls) / (stepover · feed · efficiency) × tolerance factor` |

Tolerance (`precision` ×1.35, `tight` ×2.0) now scales **finishing and holes
only** (precision adds reaming, tight adds reaming and a finish bore).

## Sources, and what they do not cover

The speed, feed and MRR formulas are standard and were checked against the
worked examples on CNC Cookbook:

- <https://www.cnccookbook.com/cutting-speed-formulas-lesson-6-and-their-11-pitfalls/>
- <https://www.cnccookbook.com/material-removal-rate-optimizing-mrr-for-bigger-profits/>

`tests/test_cutting.py` reproduces their examples (800 SFM on 0.5 in = 6112 RPM;
6112 RPM, 0.001 in, 4 flutes = 24.448 IPM). CNC Cookbook describes these as
"idealized". It publishes **no specific-cutting-force table, no titanium data and
no complete surface-speed table** (the charts are images and its calculators are
paid products, so none of that is copied here).

The per-material values in `CUTTING_DATA` (surface speed, chip load, `kc`) are
**typical carbide starting values of the kind published in tool-maker
catalogues. They are not from CNC Cookbook and have not been verified for this
shop's tools or machines.** Replace them with your tooling vendor's data.
`MachineSpec.toolpath_efficiency` (default 0.40) is a calibration knob, not a
measurement.

## Turning it on

Set in the backend environment (`.env` is read by docker compose):

```
FEATURE_CYCLE_MODEL=shadow
```

| Value | Effect |
|---|---|
| `off` (default) | Nothing changes. |
| `shadow` | The price is unchanged. `details.feature_model` is added to each priced quote with the model's breakdown, `legacy_base_cycle_min` and `ratio_to_legacy`. |
| `on` | Machining time comes from the feature model (milling only; turning stays legacy), and the legacy whole-part tolerance multiplier is dropped. |

## Status

Verified: the formulas against published examples, 23 unit tests
(`python3 -m unittest tests.test_cutting`), and the real engine run locally in
all three modes (`off` is byte-identical to before; `shadow` never changes a
price; `on` applies and does not double-count tolerance).

**Not verified: accuracy.** On synthetic parts the feature model estimates 2 to 8
times *less* cutting time than the legacy model. That gap is unexplained, not
proof that either is right. Likely contributors: the legacy model's face-count
term (about a third of a housing's time) has no counterpart here, and this model
has no per-feature toolpath overhead (entries, retracts, corner slow-downs) yet.
Do not use `on` for real quotes until it has been compared with actual
machining times.

## To make it trustworthy

1. Time 10-20 real parts and compare: `FEATURE_CYCLE_MODEL=shadow` records both
   estimates on every quote.
2. Fit `toolpath_efficiency` and the cutting data against those times.
3. Add per-feature overhead and recognise pockets, slots, bosses and turned
   diameters from the B-rep (needs a runnable OpenCASCADE environment to test).
4. Move machine specs (spindle power, max RPM, tool-change time) into the
   machine rate catalog (needs a database migration).
