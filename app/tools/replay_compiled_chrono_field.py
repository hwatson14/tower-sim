"""Replay a bracketed Rend loadout and an explicit Chrono Field timeline."""
import argparse
import json
from pathlib import Path

from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_module_account import bind_rend_build
from qe.compiled_modules import ModuleTables, build_module_model
from qe.compiled_timing import (
    PackageEvent, build_timing_model, compare_timing_observations, compile_chrono_field_replay, compile_no_perk_cooldowns,
    overlap_seconds, trace_chrono_field, trace_shared_cooldowns,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='private Rend loadout or timing observation JSON')
    parser.add_argument('--compare-observed', action='store_true', help='compare one captured opening with explicit configured stats')
    parser.add_argument('--enabled', choices=('yes', 'no'))
    parser.add_argument('--first-due', type=float, help='explicit initial cooldown due time in game seconds')
    parser.add_argument('--horizon', type=float)
    parser.add_argument('--package-time', type=float, action='append', default=[])
    parser.add_argument('--ally-package-time', type=float, action='append', default=[])
    parser.add_argument('--package-reduction', type=float, help='override the saved reduction for a controlled scenario')
    parser.add_argument('--shared-phase', type=Path,
                        help='JSON with enabled and first_due for GT/BH/DW plus availability for BH/CF')
    args = parser.parse_args()

    case = json.loads(args.capture.read_text(encoding='utf-8'))
    if args.compare_observed:
        if (args.enabled is not None or args.first_due is not None or args.horizon is not None
                or args.package_time or args.ally_package_time
                or args.package_reduction is not None or args.shared_phase is not None):
            parser.error('Observation mode reads all timing inputs from the capture.')
        comparison = _compare_opening(case)
        print(json.dumps(comparison, indent=2))
        return 0 if comparison['status'] == 'match' else 1
    if args.enabled is None or args.first_due is None or args.horizon is None:
        parser.error('Replay mode requires --enabled, --first-due and --horizon.')

    catalog = load_complete_rend_catalog('kb/global-rules/tables')
    tables = ModuleTables.load('kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    snapshot = bind_rend_build(catalog, tables, **case)
    cf_enabled = args.enabled == 'yes'
    if args.shared_phase:
        phase = json.loads(args.shared_phase.read_text(encoding='utf-8'))
        engine = build_timing_model(catalog, tables)
        enabled = phase['enabled'] | {'cf': cf_enabled}
        session = compile_no_perk_cooldowns(engine, snapshot, enabled=enabled, available=phase['available'])
    else:
        engine = build_module_model(catalog, tables)
        session = compile_chrono_field_replay(engine, snapshot, enabled=cf_enabled)
    values = session.calculate()
    packages = [PackageEvent(t) for t in args.package_time] + [PackageEvent(t, 'ally') for t in args.ally_package_time]
    reduction = values['gcomp.reduction'] if args.package_reduction is None else args.package_reduction
    trace_inputs = values | {'gcomp.reduction': reduction}
    result = {
        'saved_at': snapshot.captured_at,
        'context': 'saved tournament loadout before perks, continuous carry-clock model',
        'first_due': args.first_due,
        'horizon': args.horizon,
        'stats': values,
        'applied_package_reduction': reduction,
    }
    if args.shared_phase:
        first_due = phase['first_due'] | {'cf': args.first_due}
        traces = trace_shared_cooldowns(trace_inputs, first_due, args.horizon, packages)
        result['context'] = 'saved loadout before perks, continuous carry-clock model'
        result['shared_first_due'] = first_due
        result['weapons'] = {name: _trace_result(trace) for name, trace in traces.items()}
        if 'gt' in traces and 'bh' in traces:
            result['gt_bh_overlap_seconds'] = overlap_seconds(traces['gt'], traces['bh'])
    else:
        result.update(_trace_result(trace_chrono_field(trace_inputs, args.first_due, args.horizon, packages)))
    print(json.dumps(result, indent=2))


def _compare_opening(case):
    if case['time_base'] != 'game_seconds':
        raise ValueError('Compare a synchronized opening on the game clock.')
    if case['evidence'] not in ('recorded_game', 'synthetic'):
        raise ValueError('Label the capture evidence as recorded_game or synthetic.')
    packages = [PackageEvent(event['time'], event['kind']) for event in case['packages']]
    if any(event.time >= case['horizon'] for event in packages):
        raise ValueError('Observed packages must fall inside the trace horizon.')
    traces = trace_shared_cooldowns(case['stats'], case['first_due'], case['horizon'], packages)
    result = compare_timing_observations(
        traces, case['observed'],
        timestamp_tolerance=case['timestamp_tolerance'],
        overlap_tolerance=case['overlap_tolerance'],
    )
    if case['stats']['gcomp.reduction'] > 0 and not any(event.kind == 'regular' for event in packages):
        result['status'] = 'insufficient_events'
    return {'preset': case['preset'], 'evidence': case['evidence'], 'package_count': len(packages), **result}


def _trace_result(trace):
    return {'casts': trace.casts.tolist() if trace else [],
            'active_windows': trace.windows.tolist() if trace else [],
            'active_seconds': trace.active_seconds if trace else 0,
            'uptime': trace.uptime if trace else 0}


if __name__ == '__main__':
    raise SystemExit(main())
