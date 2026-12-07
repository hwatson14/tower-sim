"""Replay a bracketed Rend loadout and an explicit Chrono Field timeline."""
import argparse
import json
from pathlib import Path

from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_module_account import bind_rend_build
from qe.compiled_modules import ModuleTables, build_module_model
from qe.compiled_timing import (
    PackageEvent, build_timing_model, compile_chrono_field_replay, compile_no_perk_cooldowns,
    overlap_seconds, trace_chrono_field, trace_shared_cooldowns,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='private JSON with arguments for bind_rend_build')
    parser.add_argument('--enabled', required=True, choices=('yes', 'no'))
    parser.add_argument('--first-due', type=float, required=True, help='explicit initial cooldown due time in game seconds')
    parser.add_argument('--horizon', type=float, required=True)
    parser.add_argument('--package-time', type=float, action='append', default=[])
    parser.add_argument('--ally-package-time', type=float, action='append', default=[])
    parser.add_argument('--package-reduction', type=float, help='override the saved reduction for a controlled scenario')
    parser.add_argument('--shared-phase', type=Path,
                        help='JSON with enabled and first_due for GT/BH/DW plus availability for BH/CF')
    args = parser.parse_args()

    case = json.loads(args.capture.read_text(encoding='utf-8'))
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


def _trace_result(trace):
    return {'casts': trace.casts.tolist() if trace else [],
            'active_windows': trace.windows.tolist() if trace else [],
            'active_seconds': trace.active_seconds if trace else 0,
            'uptime': trace.uptime if trace else 0}


if __name__ == '__main__':
    main()
