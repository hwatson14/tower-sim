# Compiled mechanics engine: isolated rebuild, tranche 1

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
- Dense level ladders can be attached with `ladder_rule`. Missing levels are rejected; tables are frozen. Catalog ingestion and account mapping remain outstanding.
- Rule functions must be pure, finite-valued and scalar/vector compatible. Cycles, unknown dependencies, missing inputs and out-of-domain values are rejected. Stochastic state transitions and correlated event simulation are not yet implemented.

## Mechanics and evidence

21 output rules, 36 explicit primitive inputs. This is a first numerical migration slice, not 21 independently verified game mechanics. The registry is inspectable through `model().rules` (source, status, dependencies and unit). Inputs are synthetic resolved primitives. No live Rend or IDS import was used. The wall and CF rules port existing formulas; CL damage uses a caller-supplied effective multiplier and eligible trigger-hit rate. SL coverage and MVN rounding are legacy proxies. GComp is an explicit expected-clock approximation, not a stochastic package model; GT/BH effective uptime is conditional on it. GT/BH mean multipliers are time averages, not kill-weighted income predictions. The base `*.uptime` values do not include MVN/GComp, whereas `*.effective_uptime` does. No full-run, fleet, farming CPH, or actual account predictions are certified.

## Local evidence, 2026-12-07

11 focused tests passed in 0.13 s (Python 3.13.5, NumPy 2.3.5). 200 seeded mixed states checked scalar incremental and vectorised output against uncached full calculation and fresh compilation. Arithmetic anchors, disabled effects, caps, invalid input, cycle detection, ladder bounds and isolation tested. Synthetic benchmark: median 5.03 microseconds per CL delta, 22.38 microseconds per full compiled calculation, 9.72 ms for 100,000 distinct mixed changes returning 21 output arrays. No full legacy suite or same-machine old-QE benchmark run. These results must not be extrapolated to a full game graph or a full simulated run.

## Next cutover gates

1. Build a versioned Rend/IDS adapter and a canonical mechanic inventory covering all game entities, including locked ones; record unknown and approximate mechanics separately.
2. Migrate level/cost/conditional stat composition through the common rule interface with independent game/KB anchors and old-QE comparisons. Avoid duplicating authoritative formulas on the production path.
3. Add event-driven and stochastic transitions, exact cooldown overlap, scenario masks and stateful progression; benchmark their actual cost separately from scalar arithmetic.
4. Benchmark realistic complete account snapshots and 100k unique mutations, including worst-case global changes. Test invalidation and numeric parity on all families. Retire the old calculation path only after acceptance; do not merge this isolated slice as the production replacement before then.

No new optimiser, UI, or run-prediction feature in this tranche. No PB alignment in the engine.
