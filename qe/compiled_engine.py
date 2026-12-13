"""Experimental standalone numeric DAG. No imports from legacy TowerSim."""
from dataclasses import dataclass
from types import MappingProxyType
from collections import deque
import math
import numpy as np


@dataclass(frozen=True)
class Input:
    unit: str
    low: float = 0.0
    high: float = math.inf
    integer: bool = False

    def validate(self, value):
        if isinstance(value, np.ndarray):
            if value.ndim != 1 or not np.issubdtype(value.dtype, np.number):
                raise ValueError("batch inputs must be one-dimensional numeric arrays")
            if np.iscomplexobj(value) or not np.all(np.isfinite(value)) or np.any(value < self.low) or np.any(value > self.high):
                raise ValueError("input outside domain")
            if self.integer and np.any(value != np.floor(value)):
                raise ValueError("integer input required")
            return value.astype(float, copy=False)
        if not isinstance(value, (int, float, np.integer, np.floating)) or not math.isfinite(value) or not self.low <= value <= self.high:
            raise ValueError("input outside domain")
        if self.integer and int(value) != value:
            raise ValueError("integer input required")
        return float(value)


@dataclass(frozen=True)
class Rule:
    inputs: tuple[str, ...]
    function: object
    unit: str
    source: str
    status: str = "legacy_port_unverified"


class Engine:
    """Immutable model; compile requested outputs into an independent session."""
    def __init__(self, inputs, rules):
        self.inputs = MappingProxyType(dict(inputs))
        self.rules = MappingProxyType(dict(rules))
        if self.inputs.keys() & self.rules.keys():
            raise ValueError("duplicate input/rule ID")
        known = self.inputs.keys() | self.rules.keys()
        for name, rule in self.rules.items():
            if not rule.source or not callable(rule.function) or not set(rule.inputs) <= known:
                raise ValueError(f"invalid rule: {name}")
        # Validate all rules, including rules not requested by a particular session.
        self._order(tuple(self.rules))

    def _order(self, outputs):
        visiting, done, order = set(), set(), []
        def visit(name):
            if name in done:
                return
            if name in visiting:
                raise ValueError(f"cyclic dependency: {name}")
            if name not in self.inputs and name not in self.rules:
                raise KeyError(name)
            visiting.add(name)
            if name in self.rules:
                for dep in self.rules[name].inputs:
                    visit(dep)
            visiting.remove(name)
            done.add(name)
            order.append(name)
        for name in outputs:
            visit(name)
        return order

    def compile(self, state, outputs=None):
        return Session(self, state, tuple(self.rules) if outputs is None else tuple(outputs))


class Session:
    """Compile once. Every delta branches independently from a frozen baseline."""
    def __init__(self, engine, state, outputs):
        self.engine = engine
        self.outputs = tuple(dict.fromkeys(outputs))
        if not self.outputs:
            raise ValueError("at least one output required")
        order = engine._order(self.outputs)
        self._indices = {name: i for i, name in enumerate(order)}
        self._input_ids = tuple(name for name in order if name in engine.inputs)
        unknown = state.keys() - engine.inputs.keys()
        missing = set(self._input_ids) - state.keys()
        if unknown or missing:
            raise ValueError(f"unknown={sorted(unknown)}, missing={sorted(missing)}")
        self._ops = tuple((self._indices[n], tuple(self._indices[d] for d in engine.rules[n].inputs), engine.rules[n].function) for n in order if n in engine.rules)
        self._output_indices = tuple(self._indices[n] for n in self.outputs)
        downstream = {n: [] for n in order}
        for n in order:
            if n in engine.rules:
                for d in engine.rules[n].inputs:
                    downstream[d].append(n)
        self._dirty = {}
        for n in self._input_ids:
            seen, queue = set(), deque(downstream[n])
            while queue:
                d = queue.popleft()
                if d not in seen:
                    seen.add(d)
                    queue.extend(downstream[d])
            self._dirty[n] = tuple(i for i, (slot, _, _) in enumerate(self._ops) if order[slot] in seen)
        values = [None] * len(order)
        for n in self._input_ids:
            values[self._indices[n]] = engine.inputs[n].validate(state[n])
            if isinstance(values[self._indices[n]], np.ndarray):
                raise ValueError("baseline inputs must be scalar")
        self._execute(values, range(len(self._ops)))
        self._baseline = tuple(values)

    def _execute(self, values, indices):
        for i in indices:
            slot, deps, fn = self._ops[i]
            result = fn(*(values[d] for d in deps))
            if isinstance(result, np.ndarray):
                if not np.all(np.isfinite(result)):
                    raise ValueError("nonfinite formula result")
            elif not math.isfinite(result):
                raise ValueError("nonfinite formula result")
            values[slot] = result

    def _branch(self, changes, batch=False):
        values, dirty, size = list(self._baseline), set(), None
        for name, value in changes.items():
            if name not in self.engine.inputs:
                raise KeyError(name)
            if batch and isinstance(value, (list, tuple)):
                value = np.asarray(value)
            value = self.engine.inputs[name].validate(value)
            if isinstance(value, np.ndarray):
                if not batch or not len(value) or (size is not None and len(value) != size):
                    raise ValueError("batch arrays must have equal positive lengths")
                size = len(value)
            if name not in self._indices:
                continue  # known input not used by these outputs
            slot = self._indices[name]
            if not isinstance(value, np.ndarray) and value == values[slot]:
                continue
            values[slot] = value
            dirty.update(self._dirty[name])
        self._execute(values, sorted(dirty))
        return values, size, len(dirty)

    def calculate(self, changes=None):
        values, _, _ = self._branch(changes or {})
        return dict(zip(self.outputs, (values[i] for i in self._output_indices)))

    def calculate_full(self, changes=None):
        """Uncached recomputation of every compiled rule for parity and profiling."""
        values = list(self._baseline)
        for name, value in (changes or {}).items():
            if name not in self.engine.inputs:
                raise KeyError(name)
            value = self.engine.inputs[name].validate(value)
            if isinstance(value, np.ndarray):
                raise ValueError("full scalar evaluation requires scalars")
            if name in self._indices:
                values[self._indices[name]] = value
        self._execute(values, range(len(self._ops)))
        return dict(zip(self.outputs, (values[i] for i in self._output_indices)))

    def batch(self, changes):
        values, size, _ = self._branch(changes, batch=True)
        size = 1 if size is None else size
        return {n: np.array(np.broadcast_to(values[i], (size,)), copy=True) for n, i in zip(self.outputs, self._output_indices)}

    def explain(self, output, changes=None):
        if output not in self._indices:
            raise KeyError(output)
        values, _, count = self._branch(changes or {})
        rows = {}
        for n in self.engine._order((output,)):
            rule = self.engine.rules.get(n)
            rows[n] = {"value": values[self._indices[n]], "unit": rule.unit if rule else self.engine.inputs[n].unit,
                       "source": rule.source if rule else "caller supplied", "status": rule.status if rule else "input",
                       "inputs": rule.inputs if rule else ()}
        return {"output": output, "nodes": rows, "recalculated_rules": count}


def ladder_rule(level_id, values, unit, source):
    """Versioned dense level table (index zero is level zero); reject extrapolation."""
    table = np.array(values, dtype=float, copy=True)
    if table.ndim != 1 or not table.size or not np.all(np.isfinite(table)):
        raise ValueError("invalid ladder")
    table.setflags(write=False)
    def lookup(level):
        if isinstance(level, np.ndarray):
            if np.any(level < 0) or np.any(level >= len(table)) or np.any(level != np.floor(level)):
                raise ValueError("level outside catalog")
            return table[level.astype(np.intp)]
        if not 0 <= level < len(table) or int(level) != level:
            raise ValueError("level outside catalog")
        return float(table[int(level)])
    return Rule((level_id,), lookup, unit, source, "catalog_value_unverified")
