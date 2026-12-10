# Compiled mechanics engine rebuild

**Draft status.** The compiled rebuild now shares two configured timing rules with the existing stats path. Full game-mechanics coverage, independent gameplay validation and product cutover remain open.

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

## Tranche 3: core composition and catalog expansion (2026-12-07)

### Data

Rend catalog 1.8.4 / game 2026111400: 357 of 639 indexed tracks now have imported rows, totaling 16,328 rows. The 10 ladder shards were read back with unique track/level and range checks. 314 tracks contain every positive level through the reported maximum; 43 are sparse. Row completeness is not numeric effect completeness or cost certification. Rend returns at most 200 rows in full detail per track and selected windows in summary; the larger Workshop, enhancement and module slot ladders remain sparse. No interpolation or invented costs were used. The branch stores game catalog rows, not account exports; windows may reflect where the source had available rows. Costs can include sampled/inferred evidence; list prices are not discounted or purchase eligibility.

| Domain | Captured tracks | Index tracks |
|---|---:|---:|
| Ultimate weapons | 38 | 38 |
| Labs | 57 | 230 |
| Workshop | 48 | 48 |
| Workshop+ | 18 | 18 |
| Cards incl. mastery unlocks | 64 | 64 |
| Vault | 116 | 116 |
| Module slots | 16 | 16 |
| Bots / guardians / perks / modules | 0 | 125 |

`Catalog.load_many` loads explicit version-matched shards, rejecting duplicate tracks. `Track.secondary_list_cost` and its graph node retain the second currency independently of primary list cost; exact integer subtraction precedes float conversion.

### Executable mechanics

`qe.compiled_composition.build_composed_model(catalog)` extends the level model on the same indexed graph. Tower damage, HP, regen, attack speed, critical factor, raw critical chance, raw/capped defense, thorns, wall health ratio, base Coins/Kill and all three free-upgrade rates now depend directly on their relevant catalog levels and explicit modifiers. Wall and CL downstream rules consume the composed tower state. Reviewed card and Vault display-only rows have explicit typed interpretations. Card ownership, equip, mastery unlock and mastery research remain separate. Missing active mastery-at-level-zero values are rejected; no universal unlock effect is invented. Module main and substat efficiencies sum the stored stone percentage and research contribution; assist main bonus above identity scales by main efficiency, and assist roll values scale separately. Raw active substat aggregates, raw rarity/slot main multipliers, aggregate relic bonuses, runtime/perk factors and dissonance factors still require caller-supplied values. Slot-level substat unlocking, exact rarity multiplier curves and full account/build adapters are not yet executable end-to-end.

Free-upgrade rates remain uncapped where the Rend term composition permits >100%; BHD expected trigger and realized-count models are separate. This is not a wave-skip or actual CPH forecast. The 98% effective defense cap is inherited legacy KB evidence and not re-verified in the current game. Some composition terms are conditional models rather than independently game-verified formulas.

### Evidence

29 focused tests passed in 0.39 s on a locally reconstructed 102-track / 379-row source projection, including 1,000 additional mixed states checked against full calculation and vectorised parity, separate mastery/activation gating, composition anchors, missing input/row refusal and separate dual-currency pricing. All four changed source/test/benchmark files were matched to their Git blob hashes. Full checkout execution is unavailable due to outbound DNS/Git access; the full 357-track dataset passed connector-side structural checks only.

Separate local replay of 13 Rend Actual Values term breakdowns: maximum relative error 0.00515%; 11 matched to arithmetic tolerance; two large stats used rounded already-combined module terms and displayed dissonance factors as factor-equivalent inputs. This is a conditional term replay, not independent in-game validation or a complete live-account calculation. Private account inputs remain outside Git.

Reproducible synthetic benchmark (Python 3.13.5, NumPy 2.3.5, projected catalog, 250 registered rules, 104 compiled rules in the requested closure, 15 outputs, six changing inputs): 100,000 distinct candidates median 9.684 ms; mixed scalar incremental 24.031 microseconds, uncached full 100.929 microseconds; cold setup excluding JSON load 8.886 ms. Scalar lookup fast-path was also checked against a local term replay: full 356.55 to 104.11 microseconds, incremental 35.12 to 23.79 microseconds, batch 9.56 to 8.68 ms. These are narrow numerical workloads, not complete game simulations. The full legacy suite and full-account benchmarks remain open.

```sh
python -m pytest tests/qe/test_compiled_engine.py tests/qe/test_compiled_catalog.py tests/qe/test_compiled_composition.py -q
python -m app.tools.benchmark_compiled_composition
```

### Next

Complete the remaining 282 indexed tracks and 43 sparse ranges. Prioritize capturing version-matched full data exports or validating legacy tables against current source anchors rather than inventing gaps. Add raw account/build adapter for all required levels, slot activation/substat unlocks, unique effects and rarity curves; complete per-stat modifier semantics and integrate timing/event mechanics. Verify on an actual repository checkout, independent game readings and realistic full-graph workloads before retiring legacy QE. No UI/optimiser scope or production cutover yet.

## Tranche 4: full indexed inventory and slot-aware module mechanics (2026-12-07)

### Catalog status

639/639 Rend 1.8.4 tracks, 27,649 rows across 21 ladder shards. 564 complete positive-level row ranges and 75 sparse ranges. The 282 newly captured tracks (11,321 rows) passed connector-side version, membership, uniqueness and row-bound checks; together with the earlier 357 structurally checked tracks, they cover the index. All 230 lab tracks, bot, guardian, perk and module tracks have data. The 32 per-copy module cost ladders are legacy data, not current slot upgrade prices. Perk rows can encode per-pick effects; do not mistake them for cumulative multipliers. Long-ladder holes, absent numeric effects and unverified cost/activation semantics remain open.

### Module implementation

- `qe/compiled_modules.py`: numerical module identity and rarity, operating slot level, per-roll raw identity/value, eight slot thresholds, main vs substat efficiency, rarity-specific unique effects. Main-factor curves are the legacy KB curve, with Ancestral star factors and eight rounded Rend anchor comparisons (absolute tolerance 0.011x); not exact current game certification. Nonzero Primary Module Bonus research fails closed pending its exact composition rule.
- `kb/modules/tables/compiled-module-mechanics-v1.8.4.json`: pins legacy curve and 329 roll-table rows with source blob hashes; 32 current Rend module entries and 28 unique-effect rarity ladders. Current unique values override obsolete legacy values. All named raw roll aggregates are queryable; only selected core stat and UW consumers are linked. Reroll values may be supplied as observed raw values or looked up from the explicitly labelled legacy table.
- Selected unique effects connected to the existing graph: BHD, GComp, MVN, Dimension Core, Sharp Fortitude. Assist unique rarity cap is a conditional model, not a fully independently verified rule. Being Annihilator and Primordial Collapse current values are retained, but their stateful mechanics are not implemented here. Duplicate active unique effects refuse to calculate without a stacking rule. Fractional effective count rounding remains unresolved.
- `qe/compiled_module_account.py`: bracketed Rend preset adapter checks profile, preset, expected storage identities, operating levels, raw roll units and reported active thresholds. Keeps locked raw rolls for hypothetical slot upgrades. Account lab, card, relic, runtime, dissonance and other inputs still need separate binding. Private preset data was not committed.

### Validation and performance

35 focused local tests passed (0.87 s); 1,000 distinct module-change states checked against full recalculation and batch results. Local tests used the 113-track / 404-row source projection and reconstructed module table. Four new source/test/benchmark blob hashes matched the tested files. Local-only replay of a bracketed Rend preset at dataAt 2026-12-06T23:20:22.389Z (7 equipped copies, 52 recorded rolls including 7 locked): all 34 effective roll aggregates agreed with Rend-provided raw/effective roll terms to arithmetic tolerance. Assist lab percentages were interpreted using the 1pp/level ladder; locked cannon used neutral replay values. This validates the import and roll calculation, not full in-game panel or unique-effect accuracy.

Synthetic 16-output workload, 125 compiled rules, 666 registered rules in the projected model: median 30.985 ms for 100,000 distinct module changes; 99.588 us mixed incremental; 165.863 us full requested scalar calculation. Cold model/session setup 14.602 ms excluding JSON loading and module curve compilation. Python 3.13.5, NumPy 2.3.5. No complete-run throughput claim.

```sh
python -m pytest -q tests/qe/test_compiled_engine.py tests/qe/test_compiled_catalog.py tests/qe/test_compiled_composition.py tests/qe/test_compiled_modules.py
python -m app.tools.benchmark_compiled_modules
```

Added branch-only GitHub Actions smoke workflow `.github/workflows/compiled-engine-rebuild-smoke.yml`, read-only contents permission, no deployment: assert full index/data coverage, construct graph, run focused tests and benchmark. Full-checkout smoke [run 47716146349](https://github.com/hwatson14/tower-sim/actions/runs/47716146349) succeeded on commit b64013936b8f8ab1620fd504a9decc02d82700dd: all 639 tracks and 27,649 rows loaded, 1,781 registered rules, all 35 focused tests passed (0.74 s). Full-catalog benchmark (125-rule closure / 16 outputs / 100,000 distinct states): 16.776 ms batch median, 75.072 us incremental, 129.461 us full requested scalar, 22.275 ms model/session setup excluding JSON load and module curve creation; Python 3.13.18, NumPy 2.3.5. The full legacy suite, independent game correctness and complete-run throughput are still unverified.

### Next gates

1. Full data load/focused tests passed on GitHub. Resolve 75 sparse ranges from complete current sources and verify per-effect semantics; run legacy suite before cutover. Do not confuse the full Rend track index with a complete inventory of gameplay behavior.
2. Complete full-build account ingestion, remaining stat composition, perks, card/mastery rules, module unique effects, primary bonus and count rounding.
3. Implement exact event/time-based mechanics (actual package jumps, synchronized/unsynchronized clocks, wave skipping, enemy state and battle conditions), then independently validate and benchmark full-game calculations. No optimiser, UI or production cutover yet.


## Tranche 5: run perks, event timing and current perk interval (2026-12-07)

### Implemented

- `qe/compiled_run_mechanics.py` extends the same compiled module/stat graph. All 34 Rend perk IDs have explicit selected-pick gates and numeric effects, including beneficial and harmful sides of trade-offs. Run permission, perk unlock and UW availability remain distinct from permanent levels. Standard pick stacking, integer additions, trade-off research, boss-health half-strength research and fixed UW effects follow the reviewed community rules. The ILM set flag is separate from the catalog's raw mine value; the random UW grant flag does not select or instantiate a weapon. Not every perk has a downstream gameplay consumer yet.
- Perk effects feed tower HP, damage, regen, raw defense (before cap), wall/CL dependencies, free-upgrade terms and the explicit with-perks Coins/Kill output. GT/BH/CF/CL/SL timing and bonus effects are connected. GT bonus research is additive before the fixed perk; the module bonus is outside the perk. GT duration and BH qualifying-kill coin bonus research now drive their outputs directly. Caller-supplied other runtime modifiers must exclude the newly integrated effects. Free-upgrade perk stage remains legacy-modelled, not independently verified.
- Current perk-bracket interval uses actual active selected count and Waves Required research, with exact integer-rational floor at the 200/250/300/350 base brackets. It is not a complete acquisition schedule; PWR is not assumed before being selected.
- `qe/compiled_timing.py` inverts continuous virtual cooldown time t + reduction * N_regular(t) to obtain cast timestamps, retaining excess progress. Regular package events are explicit; Ally packages and exempt clocks do not receive a jump. Seeded sampling accepts explicit opportunity times, probability and guarantee flags, not invented wave or boss rules. Initial phase and all clocks are explicit. GT extension and BH/CF union windows are declared model semantics; supplied pulse offsets may be used for non-extended clocks. Multiple crossed thresholds count as modeled casts. Casts, active-window starts, coverage and overlap remain distinct. No spatial kill model or hidden tick/queue policy is asserted.
- The timing model consumes the same compiled GT/BH/CF cooldowns, durations and MVN/GComp inputs. Natural no-package finite-horizon coverage is vectorised without allocating event traces. Existing mean-clock proxy outputs remain separately labelled; event traces do not silently substitute for them.

### Sources and evidence boundaries

Rend catalog 1.8.4 / game-data version 2026111400. Community references: [perk rules](https://www.tower-hub.com/wiki/system/perks), [v29.1.3 perk mechanics](https://tower-loop.com/the-tower/perks/), [GT ordering](https://tower-loop.com/the-tower/perks/golden-tower/), [boss-health half scaling](https://tower-loop.com/the-tower/perks/boss-health-speed/), [PWR intervals](https://tower-loop.com/the-tower/perks/perk-wave-requirement/), [GT window extension](https://www.tower-hub.com/wiki/uw/golden-tower), [GComp eligibility](https://tower-loop.com/the-tower/modules/galaxy-compressor/). These are dated model/reference inputs, not game-panel verification.

A separate Rend uw-uptime-simulator call (synthetic, 600s; GT 60/20, BH 40/15, GB 50/20; 100% regular package opportunities every 30s; 10s reduction) returned 19 packages and active seconds 251/285/221. The explicit continuous model with first due = nominal period returns 250/285/220 and 19 packages. GT/BH, GT/GB, BH/GB overlap seconds: Rend sampled 144/112/105 versus continuous 150/110/105. Rend starts GT/GB windows at second 49 in this example; the new model uses a half-open continuous horizon and explicit phase. Exact equality is not claimed and timing/queue/cast conventions must be independently verified. The comparison is not calibrated by shifting phases to fit the reference.

### Full-checkout results

[GitHub run 47719031245](https://github.com/hwatson14/tower-sim/actions/runs/47719031245) on code commit 5cee3ed4eb7a81b2b79c50f238c7db7d839a3614 passed: 639 tracks, 1,893 registered rules, 48 focused tests in 2.09s. Tests cover 1,000 distinct perk-state parity cases, all 34 gates, source arithmetic anchors, bracket boundaries, 500 independent integer-tick trace oracle cases, 200 fractional no-package comparisons, event exclusions, pulses, extension, overlap and MVN/perk integration. Initial CI had one test-fixture failure (a neutral additive x-valued input was initialized to 1 rather than 0); corrected fixture and independent nonzero input assertion retained. No legacy full suite or in-game certification.

Full-checkout benchmark medians (latest run): 100,000 distinct perk states, eight outputs and 36 compiled rules, 10.377 ms; 100,000 distinct no-package periodic coverage evaluations, 0.988 ms; 1,000 distinct one-hour three-clock event traces with 97 common regular packages and overlap, 289.173 ms. Earlier successful run 47718831723 measured 9.019 ms / 0.578 ms / 155.135 ms respectively. Different CI runner performance; no full-combat throughput claim. The existing 100k module workload also ran successfully (29.215 ms latest). Reproduce with:

```sh
python -m pytest -q tests/qe/test_compiled_engine.py tests/qe/test_compiled_catalog.py tests/qe/test_compiled_composition.py tests/qe/test_compiled_modules.py tests/qe/test_compiled_timing_perks.py
python -m app.tools.benchmark_compiled_timing
```

### Next

Retain the exact conditional timing kernel; complete wave and enemy state transitions, package and wave-skip opportunity generation, combat/damage and survivability mechanics, remaining unique-effect and mastery consumers, and full account snapshot ingestion. Resolve actual activation order, tick/queue semantics, perk acquisition changes during traces, and the 75 sparse catalog ranges before full-game certification. No production cutover, UI, optimiser, or claimed complete-run prediction.


## Tranche 6: enemy scaling, wave progression and isolated combat (2026-12-07)

### Implemented

- `qe/compiled_wave.py`: independent display, enemy attack and enemy health waves; deterministic fixed-point EALS/EHLS carry, constant-time advancement over an unchanged-rate segment, piecewise rate schedules, composed Workshop/lab/module/relic/vault/enhancement terms, explicit additive and multiplicative battle-condition reductions and decay. Fixed-point precision is a declared model convention, not a measured game accumulator implementation. Free-upgrade roll counts support rates above 100% on supplied processed-wave opportunities; allocation and actual opportunity timing are separate. Skipped-wave reward multipliers do not constitute income predictions.
- Historical enemy HP/damage tables supply 76 sparse anchors from waves 1 to 100,000, across 21 normal tiers and six tournament columns. Anchor-only is the default lookup; linear interpolation must be explicitly enabled. Nonfinite cells, unsupported columns and out-of-range waves are rejected; no end-of-table plateau. Type health factors and type-specific research for 12 enemy types are separate from base-wave values. Nominal attack requires a declared type factor and scenario factor; special attacks are not implied. These tables are not current-game-certified exact curves.
- `qe/compiled_combat.py`: explicit pre/post-defense reductions, absolute defense, hit heat-up, max/current HP separation, recovery package chance/amount/cap, capped healing without resurrection, wall regeneration, normal/boss/fleet thorns distinctions, Sharp Fortitude conditional ramp, Plasma Cannon and mastery gates, vampire drain and regeneration restrictions. The isolated contact trace processes supplied contacts and continuous intervening DPS/healing, stops on destruction, and exposes the lethal-hit retaliation convention. It is not a spatial/multi-enemy simulator and has no implicit shield, death-save, rebuild or target-selection scheduling.
- Scalar fast paths remove unnecessary zero-dimensional array allocations in skip transitions, enemy table lookups, hit arithmetic and contact traces. The vectorised implementations remain in the same graph.

### Evidence and benchmarks

The retained sources are `kb/enemies/tables/enemy-health-table.csv` and `enemy-damage-table.csv`; community checks include [Tower Hub](https://www.tower-hub.com/) enemy-level-skip, enemy and combat mechanics and [TowerLoop](https://tower-loop.com/the-tower/) mechanics. These and Rend catalog 1.8.4 are conditional modelling references rather than independent game certification. Separate Rend stat-stack arithmetic anchors were checked for EALS/EHLS, defense absolute and packages. They are not a completed account-to-simulation validation. No account snapshot data was committed.

[Full-checkout CI 47720075255](https://github.com/hwatson14/tower-sim/actions/runs/47720075255) on f96d77a: 639 tracks, 1,953 registered rules, 62 focused tests passed in 1.83 s. New tests include 1,000 independent Decimal accumulator oracle comparisons, 500 batch/scalar/full calculation parity cases, sparse table rejection and explicit combat/retaliation/regen boundaries. The subsequent scalar fast-path code at 68ef9ae was tested by [CI 47720568569](https://github.com/hwatson14/tower-sim/actions/runs/47720568569): all 62 focused tests passed in 2.29 s; all benchmark steps succeeded.

| Workload | Initial CI median | Scalar fast-path CI median |
| --- | ---: | ---: |
| 100,000 wave/combat candidates, 12 outputs, 139 compiled rules | 13.563 ms | 27.782 ms |
| Mixed scalar incremental wave/combat calculation | 328.206 us | 78.126 us |
| Full requested scalar wave/combat calculation | 465.911 us | 266.449 us |
| 1,000 isolated contact traces (up to 50 contacts each, construction included) | 2,484.257 ms | 202.664 ms |

Separate GitHub runner executions, not a controlled same-hardware speedup experiment. Other vectorised workloads also slowed on the second runner; no claim of improved vectorised performance. Approximately 3.60 million distinct numerical candidate evaluations per second at the latter measured workload, not whole-run or multi-enemy combat throughput. Reproduce with `python -m pytest -q tests/qe/test_compiled_wave_combat.py` and `python -m app.tools.benchmark_compiled_wave_combat`.

### Source consolidation opportunity (proposed, not adopted)

[TheTowerSDK original](https://github.com/TmRxJD/TheTowerSDK) and [maintained fork](https://github.com/BeardedUnicorn/TheTowerSDK) expose structured game data and formulas, including enemy scaling, Workshop curves, enemy types and combat mechanics. The original scaler and coefficient source were inspected at blob hashes ff2fbfac1d48ed373aae2d4c983c8739016c039c and 131741c304644bc017c64216f87d25f65aa72717. Source comments disagree on the strength of exactness claims; treat formula outputs as candidate reference values until tested against independent game observations. The fork manifest inspected on 2026-12-07 declares version 4.0.0; that is not a verified published package release. MIT project license and upstream ISC attributions (tower-idle-toolkit), plus separately noted contributor data, must be respected. No external runtime was installed, executed or incorporated.

Next: audit version-pinned SDK coverage and game-data compatibility against Rend and existing sources, close the 75 sparse ranges and replace sparse enemy anchors only where justified. Validate complete build ingestion, tier 22+ and Mythic, actual battle-condition schedules, spawn/movement/targeting, fleet/special attacks, death saves, wall rebuild and game tick/ordering before full-game certification. Retain the fast graph as the calculation authority; no optimiser, UI, production cutover or full-run accuracy claim yet.


## Tranche 7: complete active catalog and pinned SDK wave model (2026-12-07)

### Source decisions and implementation

- The independently executed `@beardedunicorn/thetowersdk@4.0.0` package reports gitHead `68a25a70f4ddbcea38967abff8a549dc5504c499` (v29.2-era data; not the same pinned data release as Rend 1.8.4). [Source audit](https://github.com/hwatson14/tower-sim/actions/runs/47721291027): 114 workshop/enhancement/module tracks, 75 incomplete ranges, 34,511 missing positive-level rows, 12,127 initially eligible for at least partial SDK fill. SDK raw costs/units and Rend recorded costs are not interchangeable; examples include Wall Health L2 (8,400,003 Rend vs 8,200,003 SDK), module-slot L162 shards (5,130 vs 5,125), and L282 coin price (413.5e18 vs 431.5e18). No conflicting SDK prices were substituted. 
- Instead, bounded same-version Rend `rend_upgrade_cost` requests recovered 31,303 rows directly from the pricing source, with version/currency/cap/ordered-row and overlap checks. Requests use bounded ranges to avoid the 200-row truncation and smaller batches for high ELS ranges that initially failed. Nine compact source shards live under `kb/global-rules/range-completion`. The eight 1% unlocked assist baselines are free, source-labelled SDK rows; existing positive stone price/effect anchors were checked. Slot unlocks are distinct from subsequent upgrade pricing.
- `qe/compiled_complete_catalog.py`: `load_complete_rend_catalog` checks the original capture, source versions, row identities, duplicates, range boundaries and complete active positive-level ranges. 58,960 records, 639 indexed tracks, 607 active tracks complete by level-row coverage, 32 historical individual-copy module ladders excluded from pricing. `qe/compiled_catalog.py` preserves retirement, minimum priced level and completion provenance. Original sparse catalog loader remains available for historical reproducibility. Complete-row coverage does not certify every numeric effect, price or mechanic. [Full-checkout test](https://github.com/hwatson14/tower-sim/actions/runs/47722808595): 67 focused tests passed; complete active graph registers 1,889 rules (64 obsolete price rules removed).
- `app/tools/audit_towersdk.mjs` separately audits enemy formulas against the 76 retained anchor waves. [Audit](https://github.com/hwatson14/tower-sim/actions/runs/47722727290): campaign HP 1,596/1,596 and attack 1,594/1,596 within 5%; tournament-testing HP 388/388 and attack 455/456 within 5%. Actual-league context fits only 6/388 HP and 11/456 attack anchors within 5%; median absolute relative discrepancies about 59.3% HP and 17% attack. Historical tournament table is consistent with the SDK testing context, not the SDK actual-league context. This is an important modelling distinction, not evidence of actual game correctness.
- `qe/compiled_sdk_wave.py` ports the pinned SDK base-health and base-damage formula; `kb/enemies/tables/sdk-wave-profile-v4.0.0.json` contains the exact profile exported by the executed package. `SDKEnemyCurves` optionally precomputes indexed NumPy arrays for T1–24 and explicitly selected actual-league or tournament-testing contexts (seven leagues, including Mythic). Max supported requested horizon 100,000, nonfinite results rejected, no implicit interpolation or plateau. The wave graph records selected provider source/status. Legacy anchor provider retained; SDK selection explicit, not a silent replacement. `kb/enemies/sources/TheTowerSDK-v4.0.0-LICENSE-NOTICE.txt` preserves upstream attribution. No Node dependency in the Python calculation hot path.
- [Independent JS/Python parity CI](https://github.com/hwatson14/tower-sim/actions/runs/47723121742): 2,088 tier/wave/context fixtures, 4,128 finite formula checks passed, 48 matching nonfinite results, maximum finite relative discrepancy 1.3322676295501878e-15. The isolated audit uses a version-pinned public npm package, scripts disabled, read-only checkout without persisted credentials, no account data. This proves parity to the SDK, not to live game readings. The original SDK docs' conflicting accuracy descriptions are not resolved by this test.

### Integrated benchmark

[Smoke CI 47723323130](https://github.com/hwatson14/tower-sim/actions/runs/47723323130), code commit 4fa636183723c78816e280783fe2650574d51b87: 70 focused tests passed in 4.08 s, including complete-catalog + SDK graph integration. Both benchmark paths ran on the same CI job. 100,000 distinct wave/combat candidates, 12 outputs, 139 compiled rules:

| Measurement | Sparse legacy curves | Complete catalog + SDK campaign curves |
| --- | ---: | ---: |
| Batch median | 17.039 ms | 16.112 ms |
| Scalar incremental median | 64.365 us | 74.863 us |
| Full requested scalar median | 223.670 us | 245.287 us |
| Cold curve setup | 2.365 ms | 673.919 ms |

Cold SDK curve setup includes precomputation for 24 tiers through wave 100,000; no tournament curves included in this benchmark. The two workloads have different available tier populations, so this is throughput evidence, not an exact apples-to-apples speedup experiment. No complete battle simulation throughput claimed.

### Reproduce and remaining gates

```sh
python -m pytest -q tests/qe/test_compiled_complete_catalog.py tests/qe/test_compiled_sdk_wave.py
python -m app.tools.benchmark_compiled_wave_combat --complete-sdk
```

The isolated source audit and smoke workflow are branch-only, read-only and non-deploying. Primary Module Bonus composition, all remaining mechanic semantics, raw full-build Rend ingestion, exact in-game enemy scaling (especially actual league), wave/battle state transitions, target movement, shields/death saves and full legacy regression remain open. No live production cutover, account data commit, optimiser, UI or full-run performance/correctness claim. Prioritize a complete account adapter and independent panel anchors with scenario/activation state explicitly recorded; do not tune formulas to fit ambiguous aggregate run records.

## Tranche 8: saved levels and module preset from one Rend capture

`qe.compiled_module_account.bind_rend_build` accepts the raw catalog-entry batches, `modulePresets` section and module progression response for one selected preset, bracketed by two `rend_source_info` results. It checks that the account, server, save source and save timestamp agree and that the individual reads fall within the bracket. The adapter resolves slot roles from the preset's storage identities and verifies them against the module response. It joins the slot levels to the account's catalog levels and retains the raw module inputs, including locked rolls. The snapshot feeds the existing `compile_account` entry point without filling missing modifiers or activation flags.

The live replay used a single primary Rend save and an explicit preset. Thirty observed levels and 148 module inputs supplied four outputs covering Chain Lightning and the Core module. The request used explicit zero assumptions for additional Chain Lightning quantity and chance modifiers. Incremental and full calculation agreed. The account payload stays private. This checks ingestion and execution against live Rend data. Independent in-game validation, other account inputs and unsupported mechanics remain open.

All 72 focused tests passed. The complete-catalog benchmark took 15.68 ms for 100,000 candidates across 12 outputs and 139 rules on the local runner. On the same checkout and Python environment, the full suite had 229 failures and 23 errors both before and after this adapter change. The exact `main` base reproduced 250 of those 252 unsuccessful test IDs. The two additional draft failures are the QE file inventory and the compatibility-helper quarantine. Many base failures hit the committed IDS fixture's missing `Relics` header. The full suite remains a cutover gate.

## Tranche 9: Rend tournament-start panel replay

`bind_rend_tournament_start` combines explicitly selected Workshop, card and module presets with lab, card ownership, Vault, relic and tournament Dissonance inputs from one bracketed Rend save. The scenario is the start of an ordinary tournament before perks and transient buffs. It uses Rend's model-based tournament Dissonance factors for damage and HP. A required Vault level missing from both Rend views is an error unless explicitly named in `zero_vault_assumptions`. The same-rarity roll table checks two unitless Rend 1.8.4 fields, Attack Speed and Death Defy. An active Attack Speed module roll blocks the composed output until its stacking rule is verified.

The replay used one account capture for damage, HP, regen and attack speed. Changing only Damage card equip state changed damage 20× and left the other three values identical. Separate Rend catalog rows supplied the 4× card effect and 5× mastery effect. The HP module factor and regen roll term matched the displayed precision of the Rend stat comparison. The Cannon multiplier was 18.069 in TowerSim versus 18.070 in Rend. Rend's composed totals used farming context, and its run monitor and build history did not expose matching observed game panels for these two states. The three unlisted Vault nodes were supplied as explicit zero assumptions. The replay is calculation-path evidence with these conditions, and in-game panel validation remains open.

To reproduce, construct a private JSON file using the keyword arguments of `bind_rend_tournament_start` (omit its `catalog` and `tables` objects). Use the raw bracketed Rend responses and explicit preset IDs. Run from the repository root:

```sh
python -m app.tools.replay_compiled_tournament_panel /path/to/private-capture.json --benchmark
```

One local run returned 100,000 distinct candidates from four enhancement ladders in 2.96 ms median for all four outputs. Incremental and full scalar medians were 22.57 µs and 77.24 µs. The A/B states and sampled candidates matched full recomputation. All 75 focused tests passed locally. The full suite had the same 252 unsuccessful test IDs as the previous draft revision (229 failures and 23 errors). The private account payload is excluded from the repository.

## Tranche 10: saved tournament Chain Lightning replay

The tournament-start adapter can now include Chain Lightning with explicit activation. It binds the existing tower damage, UW ladder, Core multiplier and roll rules to Rend's distinct tournament Ultimate Weapon Dissonance channel. The result is a modeled damage term before crit and super crit scaling, Ultimate Crit procs, Shock, target exposure and transient effects. An unresolved active UW damage Vault node stops the calculation. Five absent Vault nodes in this capture use explicit zero assumptions, including the two UW damage nodes.

The 6 December Rend run build and 7 December saved preset agree on the replayed Chain Lightning inputs: 898× base damage, 4 base chains, 18.5% base chance, a +4 primary quantity roll, and a +15× damage roll locked on the level-171 assist. Rend's stat stack independently reports 8 chains and 18.5% chance. With other inputs held fixed, the damage roll contributes zero through level 200 and 5.25× at level 201 after 35% substat efficiency. The level change also affects the Core main multiplier. Incremental, full and batch calculations agreed for all three tested levels.

The saved state yielded a 5.2518e17 damage term with the unresolved Ultimate Damage relic term omitted, and 7.3000e17 under the alternative multiplicative assumption. Rend records a 39% relic value and marks its composition unknown. These two results are sensitivity cases. Rend supplied no observed hit for this context.

Add `chain_lightning_enabled: true` to the private tournament capture and include the Chain Lightning catalog batch, Core assist labs, Core primary bonus lab and the two named UW Vault tracks. Use the same replay command with `--core-assist-level 200 --core-assist-level 201 --benchmark`. The local run evaluated 100,000 distinct candidate states across five upgrade dimensions and 16 requested outputs in 13.63 ms median. Incremental and full scalar medians were 39.57 µs and 109.44 µs. These timings cover the calculation graph. They leave event and forward-run throughput open. All 76 focused tests passed locally, and the full suite reproduced the previous draft's 252 unsuccessful test IDs.

## Tranche 11: saved Chrono Field stats and controlled timing replay

The compiled stat graph now composes the Chrono Field slow ladder and effective Core rolls, retaining the raw 90.25% sum and the documented 90% cap as separate values. The bracketed Rend capture gave 53.5 s duration (20 s base, 30 s lab, 3.5 s assist), 46.5 s cooldown (60 s base, −10 s primary, −3.5 s assist) and 25% damage reduction against affected enemies. The selected generator preset supplies zero Galaxy Compressor reduction. The 6 December run build independently matched the base and Core roll inputs. The current catalog notes cooldown reset at each cast and overlapping slow without stacking, which agrees with the existing union-window model.

In a 300 s timeline with a first due time of 46.5 s, the saved setup covers 253.5 s continuously from its first cast. Eight supplied regular package events every 35 s, with a hypothetical 10 s reduction, move the start to 36.5 s for 263.5 s of coverage. The separate Rend sampled model with the same clock and deterministic package inputs returns starts of 46 s and 36 s, and 254 s and 264 s of coverage. Both models have continuous coverage after first activation. This checks modeled coverage within half a second and leaves actual cast timestamps, package banking, shared live clock phases and tick/queue behavior open.

Run `python -m app.tools.replay_compiled_chrono_field private-capture.json --enabled yes --first-due 46.5 --horizon 300` with the private `bind_rend_build` arguments and the Chrono Field and Core lab batches. Add the package timestamps and a reduction override to reproduce a controlled comparison. All 77 focused tests passed locally, including slow-cap crossing and both coverage cases.

## Tranche 12: Rend actual-league base enemy replay

`SDKEnemyCurves.replay_rend_tournament` now accepts a saved Rend run and binds its tier label to the pinned actual-league provider. It requires separate effective enemy health and attack waves supplied by the caller. It checks their bounds against the display wave and rejects testing context, unknown tiers and contradictory league labels. Optional comparable base observations are checked at half the supplied display resolution. The replay's outputs precede enemy-type, battle-condition and other scenario modifiers.

Rend's cycle summary confirmed `17+` as Legend and `23+` as Mythic. The new replay executed both routes. At the same supplied Legend enemy wave 1200, the SDK testing model is 2.032× the actual-league model HP and 1.152× its attack. These compare SDK contexts. The available Rend history had no matched enemy HP, enemy attack or effective level-skip wave observations. Cycle-specific battle-condition draws were also absent for the selected records. Actual-game curve validation remains open.

Run `python -m app.tools.replay_compiled_tournament_enemy private-run.json --health-wave 1200 --attack-wave 1200` with a Rend run record and known effective enemy waves. Use `--observations` for comparable base readings when available. All 79 focused tests passed locally at this stage, including context rejection and display-resolution comparisons.

## Tranche 13: shared Golden Tower, Black Hole and Death Wave clocks

The cooldown replay now consumes all four compiled weapon clocks before perks. Supply each activation gate, the BH and CF ownership gates, and the initial due times. When MVN is equipped, enabled GT, BH and DW require a common phase. CF retains its own clock. Death Wave contributes cast events, with its pulse geometry and effective damage left to the combat layer.

Two presets from one Rend capture were replayed over 600 s with zero package reduction and initial phases set to one effective period. The tournament preset used GT 120 s, BH 50 s and DW 100 s, producing 104 s of GT/BH overlap. The farming preset joined those three weapons at 70 s via MVN, producing eight shared casts and 267.2 s of GT/BH overlap. The independent Rend simulator used the same cooldowns, including the 70 s MVN period. It reported 105 s and 272 s of overlap. Its report samples one-second active windows, which can alter the apparent duration of each fractional window. Observed game phases, package banking, Death Wave pulses and cast-count validation remain open.

The existing Chrono Field replay also accepts `--shared-phase phase.json`. Supply `enabled` for GT/BH/DW, `available` for BH/CF and `first_due` for GT/BH/DW, using lower-case clock names. The capture must include the full four-UW batch plus the GT duration, Unlock Perks, CF and Core assist Substats labs. The focused suite reached 80 passing tests locally.

## Tranche 14: draft architecture checks

The QE guard now lists the exact compiled-draft files alongside the existing live inventory. The test still rejects any unlisted direct file. A redundant historical roll lookup was removed. The retained data lookup and roll alias remain covered directly. The branch smoke workflow runs the inventory and compatibility guards alongside the focused mechanic tests.

The local focused run passed 80 mechanic tests and three architecture tests. The full suite had 578 passed, 227 failed and 23 errors. All 250 unsuccessful test IDs match the tested `main` baseline exactly. That baseline still includes the legacy IDS fixture and pipeline failures.

The next saved-build composition checks need evidence for active values. The current Rend save has zero levels across all four Primary Module Bonus labs. Rend publishes the ladder values but does not establish the stacking formula from those zero-level observations. The saved Attack Speed comparison also lacks an active roll contribution. Positive Primary Module Bonus and active Attack Speed roll paths remain guarded.

## Remaining work to finish the mechanics engine

Use this order for dependent work. Run evidence collection and legacy regression diagnosis alongside it. Keep release authority and source decisions in their existing homes.

| Order | Work | Acceptance |
| --- | --- | --- |
| 1 | **Chrono Field and shared cooldowns.** Bind saved duration, cooldown, slow and relevant module/lab effects. Resolve exact cast, expiry, overlap and package behavior for Chrono Field, Golden Tower, Black Hole, Death Wave, Multiverse Nexus and Galaxy Compressor. Expand to other weapons, bots and Guardians on the same clock. | Reproduce the saved displayed values. Match independently observed cast/expiry sequences, including cap, overlap, an interrupted cycle and the boundary where a cooldown becomes ready. Mark each behavior with its evidence status. |
| 2 | **Enemy and tournament context.** Select campaign, actual league or tournament testing explicitly. Cover tier/league, wave scaling, skip state, battle conditions, enemy subtype and game version. | Compare same-context, same-wave HP and attack observations to the pinned formulas. Retain a held-out check for each released context. Source-code parity alone leaves in-game accuracy open. |
| 3 | **Complete saved-build composition.** Close unresolved modules, Primary Module Bonus labs, active Attack Speed rolls, relic and Vault stacking, plus cards, masteries, bots and Guardian effects. Bind explicit preset selections, ownership, activation, saved levels, scenario and live-run state. Reconcile source versions and keep lack of evidence visible. | From a bracketed save, explain each supported input and confirm that missing, inactive and unsupported inputs behave correctly. Reproduce full matched panels with their display precision and verify controlled one-input changes. Keep account capture payloads private. |
| 4 | **Combat and target state.** Add eligible trigger events and target availability. Verify how tower crit and super crit feed UW damage and model Ultimate Crit procs separately. Add Shock/Chain Thunder/Smite, Spotlight and module/bot target effects, then elite and fleet mechanics. | Reproduce controlled hit events and a known fleet state with explicit target HP, debuffs, timing and battle conditions. Match observed stochastic distributions within a tolerance chosen before testing. |
| 5 | **Survivability and death.** Compose damage, armor, wall, regeneration, recovery, control, contact, shields and death saves. Model available, expired and spent defensive effects. | Match controlled HP trajectories and event order around a breach or death save. Explain the reason for death on held-out runs before treating max-wave forecasts as reliable. |
| 6 | **Wave and run progression.** Join ELS, skipped waves, spawn schedules, perks, eligible upgrades, free upgrades, time and battle-condition transitions. Cover campaign, tournament and Dissonance paths within their rules. | Match recorded early/mid/late state snapshots and boundary transitions. Reproduce seeded stochastic traces and report assumptions where the game trace is unavailable. |
| 7 | **Costs and economy mechanics.** Close unlocks, discounts, exact upgrade and research costs, currency changes, kill-linked rewards, coin/cell bonuses and sync-dependent income. | Match independently recorded purchase/time deltas and measured cumulative resources for comparable runs. Keep rates derived from measured histories distinguishable from modeled rates. |
| 8 | **Coverage, validation and speed.** Track each mechanic and runtime consumer by game version, source, status and uncovered conditions. Freeze a held-out validation set. Benchmark cold load, incremental scalar, full scalar, distinct batches and event/run execution on representative builds. | Every in-scope mechanic has a known owner, executable rule or explicit gap, and a named check. Arithmetic paths agree across incremental/full/batch. Game accuracy and runtime targets are declared before acceptance on the same hardware and workload. |
| 9 | **Regression and cutover.** Diagnose the inherited IDS and legacy failures. Prove legacy behavior that must be preserved, migrate callers through a stable calculation API, and prepare cutover as a separate approval decision. | A named supported regression suite passes, intentional differences are documented against independent evidence, and the user approves release. |
| 10 | **Downstream features.** Build run prediction, upgrade comparisons, optimisation and UI against the accepted mechanics API. | Each feature has its own validation and performance gates. Recommendations trace back to versioned mechanics and scenario assumptions. |


## Configured timing in the existing stats workflow (2026-12-09)

The compiled model and QE now use the same Chrono Field slow cap. The normal
stats command publishes the configured MVN period from the selected Core
effect and owned GT, BH and DW cooldowns. The EP economy helper uses the same
whole-second rounding function with its existing inputs. GT, BH and DW
individual configured cooldowns remain available with source contributors.
MVN assumes all owned participating weapons are enabled in the configured
loadout. Actual enablement, package-driven phase, overlap and wave outcomes
still require observation.

The sanitized IDS test runs the CLI for Farming and Tourney in both stats
states. It checks the 53.5 s CF duration, 60/46.5 s cooldowns and 85/90% slow
respectively. A 120 to 130 s GT base cooldown change moves the Farming sync
proxy from 70 to 74 s. Rend 1.8.12 confirmed the source stone-track values
on 9 December. The fixture supplies synthetic module rows and reproduces
the prior Rend-based configured anchors.

The full suite reproduced the same 250 unsuccessful test IDs as the
preceding draft. The checked-in IDS export still fails parser schema
validation because it lacks the mandatory standalone Relics section. The
next migration should reconcile the current export to the parser before
using the stats workflow as a live account check. Continue with observed
clock and phase validation before timing becomes an input to wave forecasts.

## Rend account input for run_stats (2026-12-09)

The regular stats command reads a local Rend snapshot by default.
Set `TOWERSIM_REND_SNAPSHOT`, use `--rend-snapshot PATH`, or place the capture at
`input/imports/rend_snapshot.json`. Default Rend output goes to ignored
`out/rend`. Compatibility runs use `--ids CSV`, including the existing supported
IDS fixture. The optional milestone matrix retains its IDS source.

A capture is JSON schema 1 with `schema_version`, `farming_tier`, `source_before`,
`source_after`, `presets` and `captures`. Both source records are
`rend_source_info` results. Read all account responses between them and refresh
the whole capture if their save timestamps differ. `presets` maps `Farming`
and `Tourney` to positive `workshop`, `cards`, `modules` and `bots` preset IDs.
Farming tier is explicit. Select the user's current target tier for a live
comparison.

| Capture keys | Rend responses |
| --- | --- |
| `catalog` | Catalog status and version |
| `labs`, `uw`, `guardians` | Complete progression reads. Labs use compact rows, UW and guardian reads include values |
| `workshopPresets`, `modulePresets`, `cards`, `botPresets`, `relics`, `relicThemes`, `tierRecords` | Corresponding account sections |
| `catalog_attack`, `catalog_defense`, `catalog_utility`, `catalog_workshopPlus` | Catalog batches for the corresponding saved Workshop tracks |
| `summary`, `dissonance` | Account summary for league and Dissonance for tier/PB evidence |
| `Farming.module_slots`, `Tourney.module_slots` | Module-slot progression reads with each selected module preset ID |
| `Farming.module_copies`, `Tourney.module_copies` | Progression-get batches for all module names in each selected module preset |

Keep account captures local or in private storage. The runtime reads once per
stats session and uses the same QE and timing paths as IDS. TowerSim uses base
catalog values for configured timing. Live UW toggles, package clocks, per-preset
guardian/sliders and Vault effects require additional evidence or mapping.
Game-observed timing remains the prerequisite for forecast validation.

## Bot Range and opening-trace validation

A Rend snapshot may also include `catalog_bot_*` batches for the saved bots'
Range tracks, plus the `vault` account section and `catalog_vault` batch for
`harmony.bots.botRange`. Use matching catalog versions, selected preset levels
and the same save bracket. The stats command applies the resolved flat Vault
distance once in the shared range row. The named bot range remains the bare
medal value. Resolved direct effective-range overrides take precedence, and an
owned bot with a missing range input stays unresolved. Unverified Vault
combat stacking remains outside this change.

Compare a recorded opening with the existing replay command:

```sh
python -m app.tools.replay_compiled_chrono_field capture.json --compare-observed
```

The private comparison capture contains `preset`, `evidence` (`recorded_game`
or `synthetic`), `time_base` (`game_seconds`), `horizon`, `first_due`, `stats`,
`packages`, `observed`, `timestamp_tolerance` and `overlap_tolerance`.
Use a common run-start origin. `stats` takes the same GT/BH/CF/DW period,
duration and activation keys as the shared clock replay. It takes explicit
`mvn.period` and `gcomp.reduction` values and cap or tier adjustments must
already be represented in the supplied configured inputs. Use `first_due`
for each enabled weapon's initial natural due time before package acceleration.
For `packages`, supply one `time` and `kind` (`regular` or `ally`) per
observed pickup. For `observed`, supply `casts` and `active_windows` for
every enabled weapon. Clip active windows to the opening horizon and merge
touching or overlapping windows. Death Wave compares casts only and uses
an empty window list. The supplied tolerances are in game seconds.

The comparison reports observed and modeled counts, maximum cast and window-edge
errors, and GT/BH overlap duration. Missing weapon evidence, a mismatch, or
insufficient events produce a nonzero exit. A synthetic match is a model test.
Use separate real recordings for Farming and Tournament before relying on the
timing for wave forecasts.
