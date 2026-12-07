"""Replay four tournament-start stats from a private, bracketed Rend capture."""
import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np

from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_composition import enhancement
from qe.compiled_level_model import compile_account, level
from qe.compiled_module_account import TOURNAMENT_PANEL_OUTPUTS, bind_rend_tournament_start
from qe.compiled_modules import ModuleTables, build_module_model


def _benchmark(session, catalog, snapshot):
    count = 100_000
    keys = [enhancement(name + ' +') for name in ('Damage', 'Health', 'Health Regen', 'Attack Speed')]
    # Use real, well-defined ladder levels on four dimensions near this save.
    ladders = []
    for key in keys:
        track = catalog.tracks[key]
        at = snapshot.levels[key]
        start = min(at, track.max_level - 19)
        levels = np.arange(start, start + 20)
        for n in levels:
            track.effect(n)
        ladders.append(levels)
    indices = np.unravel_index(np.arange(count), tuple(map(len, ladders)))
    changes = {level(key): rows[index] for key, rows, index in zip(keys, ladders, indices)}
    elapsed = []
    for _ in range(5):
        start = perf_counter()
        batch = session.batch(changes)
        elapsed.append(perf_counter() - start)
    for i in (0, count // 2, count - 1):
        delta = {name: series[i] for name, series in changes.items()}
        full = session.calculate_full(delta)
        if session.calculate(delta) != full:
            raise RuntimeError('incremental and full candidate calculations disagree')
        np.testing.assert_allclose([batch[k][i] for k in full], list(full.values()), rtol=1e-12, atol=0)
    delta = {name: series[-1] for name, series in changes.items()}
    scalar_times = {}
    for calc in (session.calculate, session.calculate_full):
        timings = []
        for _ in range(3):
            start = perf_counter()
            for _ in range(500):
                calc(delta)
            timings.append((perf_counter() - start) / 500)
        scalar_times[calc.__name__ + '_us_median'] = median(timings) * 1e6
    return {'distinct_candidates': count, 'batch_ms_median': median(elapsed) * 1e3, **scalar_times}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='private JSON containing Rend responses and explicit preset IDs')
    parser.add_argument('--benchmark', action='store_true')
    args = parser.parse_args()
    case = json.loads(args.capture.read_text(encoding='utf-8'))
    catalog = load_complete_rend_catalog('kb/global-rules/tables')
    tables = ModuleTables.load('kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    snapshot, modifiers = bind_rend_tournament_start(catalog, tables, **case)
    engine = build_module_model(catalog, tables)
    session = compile_account(engine, snapshot, TOURNAMENT_PANEL_OUTPUTS, modifiers=modifiers)
    card_input = 'card.Damage.equipped'
    states = {}
    for label, equipped in (('damage_card_on', 1), ('damage_card_off', 0)):
        delta = {card_input: equipped}
        states[label] = session.calculate(delta)
        if states[label] != session.calculate_full(delta):
            raise RuntimeError(f'incremental and full calculations disagree for {label}')
    result = {
        'saved_at': snapshot.captured_at,
        'context': 'ordinary tournament start before perks and transient buffs',
        'source_status': 'Rend-sourced model replay',
        'zero_vault_assumptions': case.get('zero_vault_assumptions', []),
        'saved_damage_card_equipped': bool(modifiers[card_input]),
        'dissonance_damage_factor': modifiers['tower.damage.dissonance_factor'],
        'dissonance_hp_factor': modifiers['tower.hp.dissonance_factor'],
        **states,
    }
    if args.benchmark:
        result['benchmark'] = _benchmark(session, catalog, snapshot)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
