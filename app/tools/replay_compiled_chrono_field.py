"""Replay a bracketed Rend loadout and an explicit Chrono Field timeline."""
import argparse
import json
from pathlib import Path

from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_module_account import bind_rend_build
from qe.compiled_modules import ModuleTables, build_module_model
from qe.compiled_timing import PackageEvent, compile_chrono_field_replay, trace_chrono_field


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='private JSON with arguments for bind_rend_build')
    parser.add_argument('--enabled', required=True, choices=('yes', 'no'))
    parser.add_argument('--first-due', type=float, required=True, help='explicit initial cooldown due time in game seconds')
    parser.add_argument('--horizon', type=float, required=True)
    parser.add_argument('--package-time', type=float, action='append', default=[])
    parser.add_argument('--ally-package-time', type=float, action='append', default=[])
    parser.add_argument('--package-reduction', type=float, help='override the saved reduction for a controlled scenario')
    args = parser.parse_args()

    case = json.loads(args.capture.read_text(encoding='utf-8'))
    catalog = load_complete_rend_catalog('kb/global-rules/tables')
    tables = ModuleTables.load('kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    snapshot = bind_rend_build(catalog, tables, **case)
    engine = build_module_model(catalog, tables)
    session = compile_chrono_field_replay(engine, snapshot, enabled=args.enabled == 'yes')
    values = session.calculate()
    packages = [PackageEvent(t) for t in args.package_time] + [PackageEvent(t, 'ally') for t in args.ally_package_time]
    reduction = values['gcomp.reduction'] if args.package_reduction is None else args.package_reduction
    trace = trace_chrono_field(values | {'gcomp.reduction': reduction}, args.first_due, args.horizon, packages)
    result = {
        'saved_at': snapshot.captured_at,
        'context': 'saved tournament loadout before perks, continuous carry-clock model',
        'first_due': args.first_due,
        'horizon': args.horizon,
        'stats': values,
        'applied_package_reduction': reduction,
        'casts': trace.casts.tolist() if trace else [],
        'active_windows': trace.windows.tolist() if trace else [],
        'active_seconds': trace.active_seconds if trace else 0,
        'uptime': trace.uptime if trace else 0,
    }
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
