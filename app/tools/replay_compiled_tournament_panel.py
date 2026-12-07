"""Replay tournament-start stats from a private, bracketed Rend capture."""
import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np

from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_composition import enhancement, slot
from qe.compiled_level_model import compile_account, level, uw
from qe.compiled_module_account import (
    TOURNAMENT_CHAIN_LIGHTNING_OUTPUTS, TOURNAMENT_PANEL_OUTPUTS, bind_rend_tournament_start,
)
from qe.compiled_modules import ModuleTables, build_module_model


def _benchmark(session, catalog, snapshot, *, chain_lightning=False):
    count = 100_000
    if chain_lightning:
        axes = [(enhancement('Damage +'), 20), (uw('Chain Lightning', 'Damage'), 20),
                (uw('Chain Lightning', 'Chance %'), 10), (uw('Chain Lightning', 'Quantity'), 4),
                (slot('Core', 'assist'), 10)]
    else:
        axes = [(enhancement(name + ' +'), 20) for name in ('Damage', 'Health', 'Health Regen', 'Attack Speed')]
    ladders = []
    for key, width in axes:
        track = catalog.tracks[key]
        at = snapshot.levels[key]
        start = min(at, track.max_level - width + 1)
        levels = np.arange(start, start + width)
        if key.domain != 'moduleSlot':
            for n in levels:
                track.effect(n)
        ladders.append(levels)
    indices = np.unravel_index(np.arange(count), tuple(map(len, ladders)))
    changes = {level(key): rows[index] for (key, _), rows, index in zip(axes, ladders, indices)}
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
    parser.add_argument('--core-assist-level', type=int, action='append', default=[],
                        help='replay a hypothetical Core assist operating level with all other inputs fixed')
    args = parser.parse_args()
    case = json.loads(args.capture.read_text(encoding='utf-8'))
    catalog = load_complete_rend_catalog('kb/global-rules/tables')
    tables = ModuleTables.load('kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    snapshot, modifiers = bind_rend_tournament_start(catalog, tables, **case)
    engine = build_module_model(catalog, tables)
    chain_lightning = case.get('chain_lightning_enabled') is not None
    if args.core_assist_level and not chain_lightning:
        parser.error('--core-assist-level requires an explicit chain_lightning_enabled value in the capture')
    outputs = TOURNAMENT_PANEL_OUTPUTS + (TOURNAMENT_CHAIN_LIGHTNING_OUTPUTS if chain_lightning else ())
    session = compile_account(engine, snapshot, outputs, modifiers=modifiers)
    card_input = 'card.Damage.equipped'
    states = {}
    for label, equipped in (('damage_card_on', 1), ('damage_card_off', 0)):
        delta = {card_input: equipped}
        results = session.calculate(delta)
        if results != session.calculate_full(delta):
            raise RuntimeError(f'incremental and full calculations disagree for {label}')
        states[label] = {key: results[key] for key in TOURNAMENT_PANEL_OUTPUTS}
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
    if chain_lightning:
        core_assist = level(slot('Core', 'assist'))
        relic_assumed = case.get('chain_lightning_apply_ultimate_relic', False)
        _, alternate = bind_rend_tournament_start(
            catalog, tables, **(case | {'chain_lightning_apply_ultimate_relic': not relic_assumed}),
        )
        factor_input = 'cl.multiplier.other_factor'
        result['chain_lightning'] = {
            'hit_scope': 'base damage term before crit, target and transient effects',
            'enabled': bool(modifiers['cl.enabled']),
            'assumes_multiplicative_ultimate_relic': relic_assumed,
            'ultimate_relic_and_dissonance_factor': modifiers[factor_input],
            'saved': _chain_lightning_case(session, {}),
            'other_ultimate_relic_assumption': _chain_lightning_case(session, {factor_input: alternate[factor_input]}),
            'core_assist_what_if': {n: _chain_lightning_case(session, {core_assist: n}) for n in args.core_assist_level},
        }
    if args.benchmark:
        result['benchmark'] = _benchmark(session, catalog, snapshot, chain_lightning=chain_lightning)
    print(json.dumps(result, indent=2))


def _chain_lightning_case(session, changes):
    result = session.calculate(changes)
    if result != session.calculate_full(changes):
        raise RuntimeError('incremental and full Chain Lightning calculations disagree')
    return {key: result[key] for key in TOURNAMENT_CHAIN_LIGHTNING_OUTPUTS}


if __name__ == '__main__':
    main()
