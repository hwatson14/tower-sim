"""Reproduce the synthetic compiled-engine throughput benchmark from the repo root."""
import json
from pathlib import Path
import platform
import runpy
import time
import numpy as np
from qe.compiled_mechanics import model


def main():
    root = Path(__file__).resolve().parents[2]
    state = runpy.run_path(str(root / "tests/qe/test_compiled_engine.py"))["STATE"]
    engine = model()
    session = engine.compile(state)
    n = 10_000
    candidates = np.linspace(1, 200, n)
    metrics = {}
    for label, fn in [("incremental_cl", session.calculate), ("full_compiled", session.calculate_full)]:
        times = []
        for _ in range(5):
            start = time.perf_counter()
            for v in candidates:
                fn({"cl.multiplier": float(v)})
            times.append((time.perf_counter() - start) / n * 1e6)
        metrics[label + "_us_median"] = float(np.median(times))
    n = 100_000
    changes = {"cl.multiplier": np.linspace(1, 200, n), "wall.regen_pct": np.linspace(100, 300, n),
               "mvn.enabled": 1, "mvn.offset": np.linspace(-10, 10, n), "gcomp.reduction": np.linspace(0, 20, n)}
    times = []
    for _ in range(7):
        start = time.perf_counter()
        result = session.batch(changes)
        times.append(time.perf_counter() - start)
    for i in (0, 1, n // 2, n - 1):
        scalar = session.calculate_full({k: (v[i] if isinstance(v, np.ndarray) else v) for k, v in changes.items()})
        for k, v in scalar.items():
            np.testing.assert_allclose(result[k][i], v)
    metrics.update(batch_100k_ms_median=float(np.median(times) * 1000),
                   batch_candidates_per_s=int(n / np.median(times)), rules=len(engine.rules), inputs=len(engine.inputs),
                   python=platform.python_version(), numpy=np.__version__)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
