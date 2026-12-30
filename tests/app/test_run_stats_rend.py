"""Exercise the Rend source and the ordinary run_stats CLI without private data."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from input.rend_snapshot import load_rend_snapshot

ROOT = Path(__file__).resolve().parents[2]


def _snapshot():
    profile = {'id': 'fixture'}
    save = {'kind': 'primary', 'path': 'fixture'}
    connection = {'authenticated': True, 'accountDataReadable': True}
    date = '2026-12-09T00:00:00Z'
    common = {'profile': profile, 'connection': connection, 'serverVersion': 'test',
              'freshness': {'dataAt': date}}
    before = common | {'source': save | {'readAt': date}}
    after = common | {'source': save | {'readAt': '2026-12-09T00:00:02Z'}}
    captured = {'profile': profile, 'source': save | {'readAt': '2026-12-09T00:00:01Z'}}

    def section(data):
        return captured | {'data': data}

    def entities(rows):
        return captured | {'matched': len(rows), 'entities': rows}

    def weapon(name, tracks):
        return {
            'name': name, 'unlocked': True,
            'tracks': [{'track': track, 'level': 1} for track in tracks],
            'values': [{'track': track, 'level': 1, 'value': value, 'basis': 'base'}
                       for track, value in tracks.items()],
        }

    slots = [
        {'key': role, 'tracks': [{'track': 'primary', 'level': 101}],
         'meta': {'assistUnlocked': False}}
        for role in ('Cannon', 'Armor', 'Generator', 'Core')
    ]
    captures = {
        'catalog': {'catalogInstalled': True, 'catalogVersion': 'test', 'gameVersion': 1},
        'labs': entities(['lab/Chrono Field Duration :: 30']),
        'uw': entities([
            weapon('Chrono Field', {'Duration': 20, 'Slow %': 70, 'Cooldown': 60}),
            weapon('Golden Tower', {'Cooldown': 120, 'Duration': 42}),
            weapon('Black Hole', {'Cooldown': 50, 'Duration': 32}),
            weapon('Death Wave', {'Cooldown': 100}),
        ]),
        'workshopPresets': section([
            {'id': key, 'attack': [{'name': 'Range', 'level': 0}], 'defense': [], 'utility': [], 'workshopPlus': []}
            for key in (1, 2)
        ]),
        'cards': section({
            'presets': [{'id': i, 'equippedCardIds': []} for i in (2, 4)],
            'cardSlots': [], 'currentGemSlots': 19, 'currentVaultSlots': 0,
        }),
        'modulePresets': section([]),
        'botPresets': section({'presets': [
            {'id': i, 'bots': [{'name': 'Golden Bot', 'unlocked': i == 1,
                               'components': {'Range': {'level': 20 if i == 1 else 0}}}]}
            for i in (1, 2)
        ]}),
        'relics': section({'bonuses': [{'name': 'Bot Range Bonus', 'value': 12, 'unit': 'm'}]}),
        'vault': section({'v29': {'levels': {'harmony.bots.botRange': 2, 'power.attack.damage': 1}}}),
        'relicThemes': section({'theme': {'multiplier': 1}}),
        'guardians': entities([]),
        'tierRecords': section({'perTier': []}),
        'dissonance': captured | {'state': {'maxUnlockedTier': 19}, 'tiers': []},
        'summary': captured | {'summary': {'league': 'Legend'}},
    }
    for domain in ('attack', 'defense', 'utility', 'workshopPlus'):
        captures['catalog_' + domain] = captured | {'results': []}
    captures['catalog_attack']['results'].append({
        'key': 'Range', 'catalogVersion': 'test', 'gameVersion': 1,
        'entry': {'tracks': {'default': {'maxLevel': 79}}},
    })
    captures['catalog_bot_0'] = captured | {'results': [{
        'key': 'Golden Bot', 'domain': 'bot', 'catalogVersion': 'test', 'gameVersion': 1,
        'entry': {'tracks': {'Range': {
            'effectBasis': 'base',
            'levels': [{'level': 20, 'effectValue': 60, 'effectUnit': 'meters'}],
        }}},
    }]}
    captures['catalog_vault'] = captured | {'results': [{
        'key': 'harmony.bots.botRange', 'domain': 'vaultTree', 'catalogVersion': 'test', 'gameVersion': 1,
        'entry': {'tracks': {'default': {
            'effectBasis': 'as-displayed',
            'levels': [{'level': 2, 'effectDisplay': '+4m'}],
        }}},
    }]}
    choices = {
        'Farming': {'workshop': 1, 'cards': 2, 'modules': 6, 'bots': 1},
        'Tourney': {'workshop': 2, 'cards': 4, 'modules': 7, 'bots': 2},
    }
    for preset, choice in choices.items():
        name = 'Multiverse Nexus' if preset == 'Farming' else 'Dimension Core'
        module_id = 'fixture-' + name
        selected = {'id': module_id, 'name': name, 'rarity': 'Ancestral', 'type': 'Core'}
        module_preset = {'id': choice['modules']}
        captures['modulePresets']['data'].append(module_preset | {
            'primaryModules': [selected], 'assistModules': [],
            'primaryModuleIds': [module_id], 'assistModuleIds': [],
        })
        captures[f'{preset}.module_slots'] = entities(slots) | {'modulePreset': module_preset}
        captures[f'{preset}.module_copies'] = captured | {'modulePreset': module_preset, 'results': [{
            'entities': [{
                'domain': 'module', 'key': module_id, 'name': name,
                'meta': {'equipped': True, 'type': 'Core', 'rarity': 'Ancestral',
                         'equippedSlot': 'primary', 'effectiveLevel': 101,
                         'subModuleEffects': [{'slot': 1, 'active': True, 'name': 'Chrono Field - Speed Reduction',
                                               'value': 15, 'unit': '%'}] if preset == 'Tourney' else []},
            }],
        }]}
    return {'schema_version': 1, 'farming_tier': 18, 'source_before': before,
            'source_after': after, 'presets': choices, 'captures': captures}


def test_rend_is_the_default_stats_source(tmp_path, monkeypatch):
    snapshot = tmp_path / 'capture.json'
    snapshot.write_text(json.dumps(_snapshot()), encoding='utf-8')
    monkeypatch.setenv('TOWERSIM_REND_SNAPSHOT', str(snapshot))
    out = tmp_path / 'out'
    result = subprocess.run(
        [sys.executable, '-m', 'app.run_stats', '--out', str(out), '--perk-state', 'off'],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads((out / 'diagnostics.json').read_text())
    assert diagnostics['account_source']['presets'] == _snapshot()['presets']
    for mode in ('start_of_run', 'max_progression'):
        presets = json.loads((out / f'run_stats_query_rows_{mode}.json').read_text())
        farming, tourney = (presets[preset]['rows'] for preset in ('Farming', 'Tourney'))
        sync = 'derived::timing.mvn_configured_period_seconds'
        assert farming[sync]['final_value'] == 80
        assert sync not in tourney
        slow = 'state::uw.chrono_field.slow_pct'
        assert farming[slow]['final_value'] == 70
        assert tourney[slow]['final_value'] == 85
        assert any(c.get('provenance_ref') == 'Rend::UWs' for c in tourney[slow]['contributors'])
        assert farming['state::bot.golden.range_m']['final_value'] == 60
        assert tourney['state::bot.golden.range_m']['final_value'] == 0
        assert farming['state::bot.global.range_bonus_m']['final_value'] == 16
        tower_range = farming['state::tower.range_m']['final_value']
        assert farming['state::bot.golden.effective_range_m']['final_value'] == pytest.approx(76 * 1.33 * tower_range / 69.5)
    assert diagnostics['account_source']['applied_vault_effects'] == {'Bot Range': 4}


def test_rend_refuses_mixed_save_and_preset(tmp_path):
    valid = _snapshot()
    path = tmp_path / 'capture.json'
    mixed = copy.deepcopy(valid)
    mixed['source_after']['freshness'] = {'dataAt': '2026-12-09T00:00:02Z'}
    path.write_text(json.dumps(mixed), encoding='utf-8')
    with pytest.raises(ValueError, match='save changed'):
        load_rend_snapshot(path)

    mixed = copy.deepcopy(valid)
    mixed['captures']['Tourney.module_slots']['modulePreset']['id'] = 6
    path.write_text(json.dumps(mixed), encoding='utf-8')
    with pytest.raises(ValueError, match='wrong preset'):
        load_rend_snapshot(path)
