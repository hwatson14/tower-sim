"""Replay pinned actual-league enemy base stats for a Rend tournament run."""
import argparse
import json
from pathlib import Path

from qe.compiled_sdk_wave import SDKEnemyCurves, SDKWaveFormula


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='Rend run JSON with runType, tier and wave')
    parser.add_argument('--health-wave', type=int, required=True, help='effective enemy health wave')
    parser.add_argument('--attack-wave', type=int, required=True, help='effective enemy attack wave')
    parser.add_argument('--observations', type=Path,
                        help='JSON base observations keyed by health and/or attack, each with displayed and resolution')
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding='utf-8'))
    observations = json.loads(args.observations.read_text(encoding='utf-8')) if args.observations else None
    formula = SDKWaveFormula.load('kb/enemies/tables/sdk-wave-profile-v4.0.0.json')
    curves = SDKEnemyCurves(formula, max_wave=max(args.health_wave, args.attack_wave), tournament_context='league')
    result = curves.replay_rend_tournament(run, health_wave=args.health_wave, attack_wave=args.attack_wave,
                                           observations=observations)
    print(json.dumps({'source': curves.source, 'status': 'base-wave model', **result}, indent=2))


if __name__ == '__main__':
    main()
