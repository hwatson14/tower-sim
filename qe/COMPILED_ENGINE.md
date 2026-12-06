# Compiled mechanics engine: isolated rebuild, tranches 1–2

**Status:** experimental runtime, not a full game-mechanics engine or a replacement for current main. This branch deliberately does not change legacy QE, simulator or app output. Do not use its proxy outputs as verified gameplay predictions.

## Objective

Provide one reusable mechanics library for arbitrary states and repeated numerical calculations. Full-game completeness is the target; simulations, optimisers and UI are consumers, not requirements for tranche 1.

## Run

From repository root (Python 3.10+, NumPy and pytest):

```sh
python -m pytest tests/qe/test_compiled_engine.py -q
python -m app.tools.benchmark_compiled_engine
```

```python
from qe.compiled_mechanics import model
engine = model()
s = engine.compile({"tower.regen": 50, "wall.regen_pct": 200}, ["wall.regen"])
assert s.calculate() == {"wall.regen": 100}
assert s.calculate({"wall.regen_pct": 250}) == {"wall.regen": 125}
print(s.batch({"wall.regen_pct": [100, 200, 300]}))
print(s.explain("wall.regen"))
```

## Architecture

- Engine validates a complete directed acyclic graph of named inputs and executable rules with declared dependencies, units, source references and evidence statuses.
- Session compiles the requested output closure, indexed state, operation order and per-input dirty operation sets. Baseline values remain immutable by convention; each branch uses a fresh compact list. No file access, report generation or legacy imports in the hot path.
- Scalar delta execution recalculates only downstream rules. Full recomputation is an uncached parity reference. Batch execution vectorises the same rule definitions over distinct equal-length arrays; scalar values broadcast. Explanations are opt-in.
- Dense level ladders can be attached with `ladder_rule`. Missing levels are rejected; tables are frozen. Tranche 2 adds versioned catalog ingestion and a partial account-level adapter.
- Rule functions must be pure, finite-valued and scalar/vector compatible. Cycles, unknown dependencies, missing inputs and out-of-domain values are rejected. Stochastic state transitions and correlated event simulation are not yet implemented.

## Tranche 1 mechanics and evidence

21 output rules, 36 explicit primitive inputs. This is a first numerical migration slice, not 21 independently verified game mechanics. The registry is inspectable through `model().rules` (source, status, dependencies and unit). Inputs are synthetic resolved primitives. No live Rend or IDS import was used. The wall and CF rules port existing formulas; CL damage uses a caller-supplied effective multiplier and eligible trigger-hit rate. SL coverage and MVN rounding are legacy proxies. GComp is an explicit expected-clock approximation, not a stochastic package model; GT/BH effective uptime is conditional on it. GT/BH mean multipliers are time averages, not kill-weighted income predictions. The base `*.uptime` values do not include MVN/GComp, whereas `*.effective_uptime` does. No full-run, fleet, farming CPH, or actual account predictions are certified.

## Tranche 1 local evidence, 2026-12-07

11 focused tests passed in 0.13 s (Python 3.13.5, NumPy 2.3.5). 200 seeded mixed states checked scalar incremental and vectorised output against uncached full calculation and fresh compilation. Arithmetic anchors, disabled effects, caps, invalid input, cycle detection, ladder bounds and isolation tested. Synthetic benchmark: median 5.03 microseconds per CL delta, 22.38 microseconds per full compiled calculation, 9.72 ms for 100,000 distinct mixed changes returning 21 output arrays. No full legacy suite or same-machine old-QE benchmark run. These results must not be extrapolated to a full game graph or a full simulated run.

## Next cutover gates

1. Expand the tranche 2 Rend inventory into complete versioned level ladders; cover non-catalog game entities separately. Complete and verify account/build import including equipment, relics, perks, vault, unlocks and scenario gates. Do not assume a complete game inventory from the Rend catalog alone.
2. Migrate level/cost/conditional stat composition through the common rule interface with independent game/KB anchors and old-QE comparisons. Avoid duplicating authoritative formulas on the production path.
3. Add event-driven and stochastic transitions, exact cooldown overlap, scenario masks and stateful progression; benchmark their actual cost separately from scalar arithmetic.
4. Benchmark realistic complete account snapshots and 100k unique mutations, including worst-case global changes. Test invalidation and numeric parity on all families. Retire the old calculation path only after acceptance; do not merge this isolated slice as the production replacement before then.

No new optimiser, UI, or run-prediction feature in this tranche. No PB alignment in the engine.

## Tranche 2: data and level-driven calculations (2026-12-07)

### Implemented

- Rend catalog 1.8.4, game version 2026111400: all 13 reported domains, 536 entities and 639 indexed tracks. The captured inventory is not an exhaustive inventory of non-catalog mechanics.
- Initial 23 entities, 50 ladders and 1,201 level records: all UW catalog entities (including unlock ladders and UW+), and 12 labs. No account-specific export included in the committed tables.
- `qe.compiled_catalog.Catalog`: version matching, unique track identities, exact integer primary list-price and unboosted-time range sums, level-dependent effect lookups, refusal of missing/out-of-range rows and generated dependency coverage. The batch engine converts prices to float64 only after integer subtraction; use Track.list_cost for exact scalar list prices.
- `qe.compiled_account`: partial cold-path import of Rend catalog_entry account levels with before/after capture and profile checks; adapts existing IDS AccountState for labs and ordinary UW tracks. Preset, unlock, module, perk and current composed-stat inputs remain explicit.
- `qe.compiled_level_model`: 25 catalog tracks linked to non-catalog runtime rules on the locally tested slice. Changes to levels now propagate into wall regen/fortification/thorns, CF timing/DR, CL base damage/chance/quantity, GT/BH/DW timing and SL conditional outputs. Adds target-specific Shock, Chain Thunder and Smite rule paths. Resolved additive and multiplicative modifiers remain explicitly caller supplied, not an implementation of all module/relic/perk composition.
- Coverage distinguishes unloaded tracks, catalog-only tracks and runtime-linked tracks. Runtime linkage is not independent mechanic verification.

### Validation

All 50 committed ladders were read back and checked for inventory membership, contiguous returned levels and max-level endpoints. Three unlock ladders have no numeric effect row; that is not a missing numeric effect claim. Local Python execution used a manually projected subset of the returned game data (28 tracks, 109 rows), since this environment cannot fetch the repository via Git/HTTPS. Code and tests were verified against the published Git blob hashes. Full catalog checkout execution remains outstanding.

21 focused tests passed (0.20 s), including 500 distinct mixed level states checked against uncached scalar full recalculation, price range and large-integer cancellation checks, missing rows, level/activation separation, account version gates and target-specific calculations. Separate Rend upgrade_cost responses matched list-price anchors (CL Damage 19→21: 796 stones; CL Chance 9→10: 170 stones; Wall Regen 25→26: 187,830,000,000 coins and 14,268,000 unboosted seconds). This confirms agreement with Rend, not independent in-game validation. Projected bracketed live account levels were successfully used for a CL and Wall Regen base-effect/cost query. No effective-cost discounts or full build prediction are claimed.

Benchmark: 110 registered rules in the local projection; eight requested outputs, five varying candidate inputs, 100,000 distinct candidate states. Median batch 6.95 ms; median mixed scalar incremental 22.27 µs; full recalculation of requested closure 39.03 µs. Cold model/session setup excluding JSON load: 2.41 ms. Python 3.13.5 / NumPy 2.3.5. This is a small numeric workload, not 100,000 complete simulations. No legacy full suite, full-catalog Python test, or same-machine QE comparison was run.

### Reproduce on repository checkout

```sh
python -m pytest tests/qe/test_compiled_engine.py tests/qe/test_compiled_catalog.py -q
python -m app.tools.benchmark_compiled_catalog
```

### Next gate

Import the remaining 589 catalog ladders in bounded verified batches. Prioritise workshop, enhancements and remaining labs; implement explicit modifier/activation composition as executable rule dependencies rather than leaving composed stats as manual inputs. Cover enemy/wave/geometry, battle conditions and other non-catalog mechanics. Verify the complete catalog and account loader on a normal checkout, then add stateful temporal/stochastic mechanics. The branch remains draft, not production cutover.
