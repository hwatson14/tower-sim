"""Cold-path, versioned Rend data adapter for the standalone calculation engine.

Catalog values are base/list values, not composed stats or purchase eligibility.
No network I/O in the engine. A missing row is never filled by extrapolation.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from types import MappingProxyType
from urllib.parse import quote
import numpy as np

from .compiled_engine import Engine, Input, Rule


@dataclass(frozen=True, order=True)
class TrackId:
    domain: str
    entity: str
    track: str = "default"

    @property
    def prefix(self):
        return "catalog/" + "/".join(quote(s, safe="") for s in (self.domain, self.entity, self.track))


def _level(value):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < 0:
        raise ValueError(f"invalid level: {value!r}")
    return int(value)


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return n if n.is_finite() else None


def _integer_amount(value):
    n = _number(value)
    return int(n) if n is not None and n >= 0 and n == n.to_integral_value() else None


class Track:
    """Exact integer primary list-price/time ladders and numeric base effects."""
    def __init__(self, identity, raw, source):
        self.id = identity
        self.source = source + (('; ' + raw['completion_source']) if raw.get('completion_source') else '')
        self.pricing_retired = bool(raw.get('pricing_retired',False))
        self.pricing_min_level = _level(raw.get('pricing_min_level',0))
        self.max_level = _level(raw['maxLevel'])
        self.currency = raw.get('currency')
        self.is_plus = bool(raw.get('isPlusTrack'))
        self.unlock_requirement = raw.get('unlockRequirement')
        self.effect_basis = raw.get('effectBasis')
        # Never pretend secondary-currency data or an inferred cost is certified.
        self.rows = MappingProxyType(self._rows(raw['levels']))
        self._effect = tuple(_number(self.rows.get(i, {}).get('effectValue')) for i in range(self.max_level + 1))
        self._cost, self._cost_missing = self._prefix('cost')
        self._time, self._time_missing = self._prefix('durationSeconds1x')
        currencies = {r.get('secondaryCurrency') for r in self.rows.values() if r.get('secondaryCurrency')}
        if len(currencies) > 1:
            raise ValueError(f'conflicting secondary currencies: {self.id}')
        self.secondary_currency = next(iter(currencies), None)
        self._secondary_cost, self._secondary_missing = self._prefix('secondaryCost')
        self.effect_unit = self._unit()

    def _rows(self, rows):
        result = {}
        for row in rows:
            n = _level(row['level'])
            if n > self.max_level or n in result:
                raise ValueError(f"invalid or duplicate catalog row {self.id}: {n}")
            result[n] = MappingProxyType(dict(row))
        return result

    def _prefix(self, field):
        totals, missing = [0], [0]
        for level in range(1, self.max_level + 1):
            value = _integer_amount(self.rows.get(level, {}).get(field))
            totals.append(totals[-1] + (0 if value is None else value))
            missing.append(missing[-1] + int(value is None))
        return tuple(totals), tuple(missing)

    def _unit(self):
        # Only infer from unambiguous, uniform display suffixes. Otherwise retain raw units.
        units = set()
        for row in self.rows.values():
            if _number(row.get('effectValue')) is None:
                continue
            unit = row.get('effectUnit')
            if unit:
                units.add({'percent':'pp','seconds':'s','multiplier':'x'}.get(unit, unit))
                continue
            display = str(row.get('effectDisplay', '')).strip()
            suffix = next((u for u in ('%', 's', 'm', 'x') if display.endswith(u) and _number(display[:-1]) is not None), None)
            units.add({'%':'pp'}.get(suffix, suffix) or 'catalog_raw')
        return units.pop() if len(units) == 1 else 'catalog_raw'

    def _check(self, level):
        level = _level(level)
        if level > self.max_level:
            raise ValueError(f"level outside catalog: {self.id} {level}")
        return level

    def effect(self, level):
        level = self._check(level)
        value = self._effect[level]
        if value is None:
            raise ValueError(f"missing numeric base effect: {self.id} L{level}")
        return float(value)

    def _range(self, start, target, totals, missing):
        start, target = self._check(start), self._check(target)
        if self.pricing_retired:
            raise ValueError(f'retired per-copy pricing; use moduleSlot: {self.id}')
        if start < self.pricing_min_level or target < start or missing[target] != missing[start]:
            raise ValueError(f"invalid or incompletely priced range: {self.id} {start}->{target}")
        return totals[target] - totals[start]

    def list_cost(self, start, target):
        """Exact integer list cost for covered ranges, not effective spend or unlock checks."""
        if not self.currency:
            raise ValueError(f"missing currency: {self.id}")
        return self._range(start, target, self._cost, self._cost_missing)

    def secondary_list_cost(self, start, target):
        if not self.secondary_currency:
            raise ValueError(f'missing secondary currency: {self.id}')
        return self._range(start, target, self._secondary_cost, self._secondary_missing)

    def research_seconds_1x(self, start, target):
        return self._range(start, target, self._time, self._time_missing)

    @property
    def coverage(self):
        return {'rows': len(self.rows), 'max_level': self.max_level,
                'cost_steps': self.max_level - self._cost_missing[-1],
                'effect_levels': sum(v is not None for v in self._effect),
                'time_steps': self.max_level - self._time_missing[-1],
                'secondary_cost_steps': self.max_level - self._secondary_missing[-1],
                'pricing_retired': self.pricing_retired, 'pricing_min_level': self.pricing_min_level}

    def bind(self, inputs, rules, *, level_zero_effect=None):
        """Add lookup/range nodes; explicit level-zero overrides only when a caller has evidence."""
        p = self.id.prefix
        level = p + '/level'
        start = p + '/from_level'
        inputs[level] = Input('level', high=self.max_level, integer=True)
        if any(v is not None for v in self._effect) or level_zero_effect is not None:
            table = np.array([np.nan if v is None else float(v) for v in self._effect])
            if level_zero_effect is not None and self._effect[0] is None:
                table[0] = float(level_zero_effect)
            table.setflags(write=False)
            def lookup(n):
                value = table[n.astype(np.intp)] if isinstance(n, np.ndarray) else float(table[int(n)])
                if isinstance(value, np.ndarray):
                    valid = np.all(np.isfinite(value))
                else:
                    valid = np.isfinite(value)
                if not valid:
                    raise ValueError(f"missing effect row: {self.id}")
                return value
            status = 'catalog_with_explicit_level_zero_assumption' if level_zero_effect is not None else 'catalog_base_unverified'
            rules[p+'/base_effect'] = Rule((level,), lookup, self.effect_unit, self.source, status)
        if self.pricing_retired:
            return
        for field, totals, missing, unit in [('list_cost', self._cost, self._cost_missing, self.currency),
                                            ('research_seconds_1x', self._time, self._time_missing, 's'),
                                            ('secondary_list_cost', self._secondary_cost, self._secondary_missing, self.secondary_currency)]:
            if not unit or self.max_level == missing[-1]:
                continue
            inputs[start] = Input('level', low=self.pricing_min_level, high=self.max_level, integer=True)
            # Exact integer differences before the numerical engine's float64 conversion.
            # Python integers handle tables larger than int64 without cancellation.
            arr = np.array(totals, dtype=np.int64 if totals[-1] <= np.iinfo(np.int64).max else object)
            gaps = np.array(missing, dtype=np.int64)
            arr.setflags(write=False); gaps.setflags(write=False)
            def delta(a, b, arr=arr, gaps=gaps, totals=totals, missing=missing):
                if not isinstance(a, np.ndarray) and not isinstance(b, np.ndarray):
                    return float(self._range(int(a), int(b), totals, missing))
                a, b = np.asarray(a, dtype=np.intp), np.asarray(b, dtype=np.intp)
                if np.any(a < self.pricing_min_level) or np.any(b < a) or np.any(gaps[b] != gaps[a]):
                    raise ValueError(f"invalid or incomplete range: {self.id}")
                return np.asarray(arr[b] - arr[a], dtype=np.float64)
            rules[p+'/'+field] = Rule((start, level), delta, unit, self.source, 'catalog_list_value_float64_unverified')


class Catalog:
    def __init__(self, index, ladders):
        metadata = tuple(index.get(k) for k in ('schema_version','catalog','catalog_version','game_version'))
        if metadata[0] != 1 or metadata[1] != 'rend' or not all(metadata[2:]) or metadata != tuple(ladders.get(k) for k in ('schema_version','catalog','catalog_version','game_version')):
            raise ValueError('catalog/index version mismatch')
        self.version, self.game_version = metadata[2:]
        identities = []
        for domain, entries in index['domains'].items():
            for entry in entries:
                identities.extend(TrackId(domain, entry['key'], t) for t in entry['tracks'])
        if len(set(identities)) != len(identities):
            raise ValueError('duplicate inventory track')
        self.inventory = frozenset(identities)
        tracks = {}
        for entry in ladders['entries']:
            for name, raw in entry['tracks'].items():
                identity = TrackId(entry['domain'], entry['key'], name)
                if identity not in self.inventory or identity in tracks:
                    raise ValueError(f'unknown or duplicate ladder {identity}')
                source = f'Rend {self.version} game {self.game_version}: {identity.domain}/{identity.entity}/{identity.track}'
                tracks[identity] = Track(identity, raw, source)
        self.tracks = MappingProxyType(tracks)

    @classmethod
    def load(cls, index_path, ladders_path):
        return cls(json.loads(Path(index_path).read_text(encoding='utf-8')), json.loads(Path(ladders_path).read_text(encoding='utf-8')))

    @classmethod
    def load_many(cls, index_path, ladder_paths):
        """Load explicit version-matched shards; duplicate tracks are rejected."""
        index = json.loads(Path(index_path).read_text(encoding='utf-8'))
        fields = ('schema_version', 'catalog', 'catalog_version', 'game_version')
        meta = {k: index[k] for k in fields}
        entries = []
        for path in ladder_paths:
            shard = json.loads(Path(path).read_text(encoding='utf-8'))
            if any(shard.get(k) != v for k, v in meta.items()):
                raise ValueError(f'catalog shard version mismatch: {path}')
            entries.extend(shard['entries'])
        return cls(index, dict(meta, entries=entries))

    def engine(self):
        inputs, rules = {}, {}
        for track in self.tracks.values():
            track.bind(inputs, rules)
        return Engine(inputs, rules)

    def coverage(self, engine=None):
        # Cold-path dependency audit. Data coverage is not mechanic verification.
        usage = {k: {} for k in self.inventory}
        lookup = {k.prefix+'/level': k for k in self.inventory}
        if engine is not None:
            for name, rule in engine.rules.items():
                if name.startswith('catalog/'):
                    continue
                for dep in engine._order((name,)):
                    if dep in lookup:
                        usage[lookup[dep]][name] = rule.status
        return [{'domain': k.domain, 'entity': k.entity, 'track': k.track,
                 'data': self.tracks[k].coverage if k in self.tracks else None,
                 'runtime_outputs': usage[k],
                 'status': 'runtime_linked' if usage[k] else 'catalog_only' if k in self.tracks else 'unloaded',
                 'mechanics_verified': False} for k in sorted(self.inventory)]
