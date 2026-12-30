"""Read a private, bracketed Rend capture into the existing typed account state."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path

from input.state_types import (
    AccountState, BotUpgradeSnapshot, CardSnapshot, GuardianTrackSnapshot,
    ModulePresetSelection, ModuleSnapshot, ModuleSubstat, ModuleSystemState,
    TableSnapshot, UltimateWeaponSnapshot, UwPlusTrackSnapshot, UwTrackSnapshot,
    WorkshopEnhancementSnapshot, WorkshopEntrySnapshot,
)

PRESETS = ('Farming', 'Tourney')
WORKSHOP_DOMAINS = ('attack', 'defense', 'utility', 'workshopPlus')
WORKSHOP_NAMES = {
    'Super Crit Chance': 'Super Critical Chance', 'Super Crit Mult': 'Super Critical Mult',
    'Orb Quantity': 'Orbs', 'Coins / Kill Bonus': 'Coin / Kill Bonus', 'Coins / Wave': 'Coin / Wave',
    'Max Recovery': 'Max Amount', 'Recovery Package Chance': 'Package Chance',
}
UW_TRACK_NAMES = {
    'Bonus': 'Multiplier', 'Damage Mult': 'Damage', 'Slow %': 'Speed Reduction',
    'Chance %': 'Chance',
}
RELIC_NAMES = {
    'Damage Bonus': 'Damage', 'Attack Speed Bonus': 'Attack Speed',
    'Crit Chance Bonus': 'Crit Chance', 'Crit Factor Bonus': 'Crit Factor',
    'Damage / Meter Bonus': 'Damage per Meter', 'Super Crit Factor Bonus': 'Supercrit Multiplier',
    'Super Crit Chance': 'Supercrit Chance',
    'Rend Armor Mult Bonus': 'Rend Armor Multiplier', 'Health Bonus': 'Health',
    'Health Regen Bonus': 'Health Regen', 'Defense Bonus': 'Defense Pct',
    'Defense Absolute Bonus': 'Defense Absolute', 'Thorn Damage Bonus': 'Thorns',
    'Knockback Force Bonus': 'Knockback Force', 'Orb Speed Bonus': 'Orb Speed',
    'Wall Rebuild Bonus': 'Wall Rebuild', 'Cash Bonus': 'Cash',
    'Coin Bonus': 'Coins', 'Free Attack Upgrade Bonus': 'Free Attack Upgrade',
    'Free Defense Upgrade Bonus': 'Free Defense Upgrade',
    'Free Utility Upgrade Bonus': 'Free Utility Upgrade',
    'Recovery Amount Bonus': 'Recovery Amount',
    'Enemy Health Level Skip Bonus': 'Enemy Health Level Skip',
    'Enemy Attack Level Skip Bonus': 'Enemy Attack Level Skip',
    'Ultimate Damage Bonus': 'Ultimate Damage', 'Lab Speed Bonus': 'Lab Speed',
    'Bot Range Bonus': 'Bot Range',
}
ROLE_NAMES = ('Cannon', 'Armor', 'Generator', 'Core')
DISSONANCE_CHANNELS = {
    'damage': 'attack', 'health': 'defense', 'coin': 'utility',
    'ultDamage': 'ultimate_weapons',
}


def _timestamp(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if timestamp.tzinfo is None:
        raise ValueError('Rend timestamps must include a timezone.')
    return timestamp


def _level(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError('Rend levels must be nonnegative integers.')
    return value


def _number(value: object) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError('Rend supplied a missing or nonfinite numeric value.')
    return float(value)


def _index(rows: list[dict], key: str) -> dict:
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f'Duplicate Rend identity in {key}.')
    return result


def _entities(result: dict) -> list[dict]:
    entities = result['entities']
    if result.get('nextOffset') is not None or len(entities) != result['matched']:
        raise ValueError('Rend progression capture is incomplete.')
    return entities


def _bracket(before: dict, after: dict, responses: list[dict]) -> None:
    identity = lambda r: (r['profile']['id'], r['source']['kind'], r['source']['path'])
    if identity(before) != identity(after) or before['serverVersion'] != after['serverVersion']:
        raise ValueError('Rend profile, save source or server changed during capture.')
    if any(not all(info['connection'].get(key) is True for key in ('authenticated', 'accountDataReadable'))
           for info in (before, after)):
        raise ValueError('Rend capture requires authenticated account access.')
    if _timestamp(before['freshness']['dataAt']) != _timestamp(after['freshness']['dataAt']):
        raise ValueError('Rend save changed during capture. Refresh all sections together.')
    start, end = (_timestamp(x['source']['readAt']) for x in (before, after))
    for response in responses:
        if identity(response) != identity(before) or not start <= _timestamp(response['source']['readAt']) <= end:
            raise ValueError('Rend response does not belong to the bracketed save.')


def _labs(response: dict) -> dict[str, int]:
    levels = {}
    for row in _entities(response):
        match = re.fullmatch(r'lab/(.+) :: (\d+)', row)
        if not match or match[1] in levels:
            raise ValueError('Invalid or duplicated Rend lab level.')
        levels[match[1]] = int(match[2])
    return levels


def _workshop(response: dict, maxima: dict, preset_ids: dict) -> tuple[dict, dict]:
    saved = _index(response['data'], 'id')
    entries = {}
    enhancements = {}
    for preset, choice in preset_ids.items():
        for domain in WORKSHOP_DOMAINS:
            for row in saved[choice['workshop']][domain]:
                raw_name = row['name']
                name = WORKSHOP_NAMES.get(raw_name, raw_name)
                level = _level(row['level'])
                maximum = maxima.get(domain, {}).get(raw_name)
                if maximum is not None and level > maximum:
                    raise ValueError(f'Rend Workshop level exceeds catalog maximum for {name}.')
                target = enhancements if domain == 'workshopPlus' else entries
                if name not in target:
                    data = {'name': name, 'preset_levels': {}, 'max_level': maximum, 'category': domain}
                    target[name] = (WorkshopEnhancementSnapshot(current_multiplier=None, **data)
                                    if domain == 'workshopPlus' else
                                    WorkshopEntrySnapshot(unlocked=None, preset_values={}, **data))
                target[name].preset_levels[preset] = level
    return entries, enhancements


def _weapons(response: dict) -> tuple[dict, dict, dict]:
    weapons, tracks, plus = {}, {}, {}
    for row in _index(_entities(response), 'name').values():
        name = row['name']
        unlocked = row['unlocked']
        if type(unlocked) is not bool:
            raise ValueError(f'Missing Rend ownership for {name}.')
        values = _index(row['values'], 'track')
        for track in row['tracks']:
            key = track['track']
            level = _level(track['level'])
            value = values.get(key, {})
            if key == 'plus':
                if track.get('plusUnlocked') is True and value.get('catalogTrack'):
                    ability = value['catalogTrack']
                    plus[f'{name}::{ability}'] = UwPlusTrackSnapshot(name, ability, 'True', str(level))
                continue
            label = UW_TRACK_NAMES.get(key, key)
            base = None
            if value.get('basis') == 'base' and value.get('level') == level and value.get('value') is not None:
                base = _number(value['value'])
            tracks.setdefault(name, []).append(UwTrackSnapshot(name, label, level, str(level), base))
        owned_tracks = tracks.get(name, [])
        weapons[name] = UltimateWeaponSnapshot(
            name, str(unlocked), [t.level_token for t in owned_tracks], [t.resolved_value for t in owned_tracks],
        )
    for name in ('Chrono Field', 'Golden Tower', 'Black Hole', 'Death Wave'):
        required = {'Cooldown', 'Duration', 'Speed Reduction'} if name == 'Chrono Field' else {'Cooldown'}
        if ((name not in weapons) or (weapons[name].unlocked == 'True' and not required.issubset(
                t.track_name for t in tracks.get(name, []) if t.resolved_value is not None))):
            raise ValueError(f'Rend capture lacks base timing inputs for {name}.')
    return weapons, tracks, plus


def _cards(response: dict, labs: dict, ids: dict) -> tuple[dict, dict, int]:
    data = response['data']
    saved = _index(data['presets'], 'id')
    inventory = _index(data['cardSlots'], 'id')
    cards = {
        row['name']: CardSnapshot(row['name'], _level(row['level']), row['mastery'], labs.get(row['name'] + ' Mastery'))
        for row in inventory.values()
    }
    presets = {
        name: [inventory[key]['name'] for key in saved[selection['cards']]['equippedCardIds']]
        for name, selection in ids.items()
    }
    return cards, presets, _level(data['currentGemSlots']) + _level(data['currentVaultSlots'])


def _rolls(copy: dict) -> list[ModuleSubstat]:
    rolls = _index(copy['meta']['subModuleEffects'], 'slot')
    mapped = []
    for roll in rolls.values():
        if type(roll['active']) is not bool:
            raise ValueError('Missing Rend module roll activation state.')
        if not roll['active']:
            continue
        name, unit = roll['name'], roll.get('unit')
        number = _number(roll['value'])
        if name == 'Death Defy' and unit is None:
            if not 0 <= number <= 1:
                raise ValueError('Unitless Rend Death Defy must be a fraction.')
            number, unit = number * 100, '%'
        # Existing compiler consumes display values and routes aliases through KB.
        suffix = {'%': '%', 'percent': '%', 's': 's', 'seconds': 's', 'x': 'x', 'm': 'm',
                  '°': '', None: '', '': ''}.get(unit)
        if suffix is None:
            raise ValueError(f'Unknown Rend module roll unit for {name}.')
        mapped.append(ModuleSubstat(name, f'{number:g}{suffix}'))
    return mapped


def _modules(saved: dict, slots: dict, copies: dict, preset_id: int) -> tuple[dict, dict, dict]:
    selected, systems, inventory = {}, {}, {}
    if any(r['modulePreset']['id'] != preset_id for r in (slots, copies)):
        raise ValueError('Rend module response was read for the wrong preset.')
    slot_rows = _index(_entities(slots), 'key')
    equipped = _index([
        row for group in copies['results'] for row in group['entities']
        if row['domain'] == 'module' and row['meta']['equipped']
    ], 'key')
    matched = set()
    by_role = {side: _index(saved[f'{side}Modules'], 'type') for side in ('primary', 'assist')}
    for side, by_type in by_role.items():
        if set(saved[f'{side}ModuleIds']) != {item['id'] for item in by_type.values()}:
            raise ValueError('Rend module preset copy IDs disagree.')
    for role in ROLE_NAMES:
        slot = slot_rows[role]
        meta = slot['meta']
        unlocked = meta['assistUnlocked']
        if type(unlocked) is not bool:
            raise ValueError(f'Invalid Rend assist unlock for {role}.')
        levels = _index(slot['tracks'], 'track')
        systems[role.lower()] = ModuleSystemState(
            role.lower(), unlocked, _level(levels['assist']['level']) if unlocked else None,
            meta['assistUniqueEffectBoost'] if unlocked else None,
            _number(meta['assistMultiplierEfficiencyEffective']) / 100 if unlocked else None,
            _number(meta['assistSubstatEfficiencyEffective']) / 100 if unlocked else None,
        )
        names = {}
        for side, by_type in by_role.items():
            assignment = by_type.get(role)
            names[side] = None
            if assignment is None:
                continue
            key = assignment['id']
            copy = equipped[key]
            detail = copy['meta']
            level = _level(levels[side]['level'])
            if ((detail['type'], detail['equippedSlot'], detail['effectiveLevel']) != (role, side, level)
                    or copy['name'] != assignment['name'] or detail['rarity'] != assignment['rarity']
                    or not level or (side == 'assist' and not unlocked)):
                raise ValueError('Rend module copy does not match its assigned slot.')
            matched.add(key)
            name = copy['name']
            if name in inventory:
                raise ValueError('Duplicate module name within one Rend preset.')
            names[side] = name
            inventory[name] = ModuleSnapshot(name, role.lower(), re.sub(r'^(Ancestral) (\d) Star$', r'\1 \2*', detail['rarity']), level, None, _rolls(copy))
        selected[role.lower()] = ModulePresetSelection(**names)
    if matched != set(equipped):
        raise ValueError('Rend module copy coverage disagrees with preset.')
    return systems, selected, inventory


def _bot_range_ladders(captures: dict) -> dict[str, dict[int, float]]:
    catalog = _index([
        row for key, response in captures.items() if key.startswith('catalog_bot_')
        for row in response['results']
    ], 'key')
    ladders = {}
    for name, row in catalog.items():
        track = row['entry']['tracks']['Range']
        if row['domain'] != 'bot' or track['effectBasis'] != 'base':
            raise ValueError(f'Rend bot range catalog must provide base range for {name}.')
        levels = _index(track['levels'], 'level')
        if any(r['effectUnit'] != 'meters' for r in levels.values()):
            raise ValueError(f'Unexpected Rend range unit for {name}.')
        ladders[name] = {_level(n): _number(r['effectValue']) for n, r in levels.items()}
    return ladders


def _vault_bot_range(captures: dict) -> dict[str, float]:
    """Read the account-level flat Bot Range effect from the matching catalog row."""
    if 'vault' not in captures or 'catalog_vault' not in captures:
        return {}
    node = 'harmony.bots.botRange'
    level = captures['vault']['data']['v29']['levels'].get(node)
    if level is None or _level(level) == 0:
        return {}
    row = _index(captures['catalog_vault']['results'], 'key')[node]
    track = row['entry']['tracks']['default']
    effect = _index(track['levels'], 'level')[level]
    match = re.fullmatch(r'\+(\d+(?:\.\d+)?)m', effect['effectDisplay'])
    if row['domain'] != 'vaultTree' or track['effectBasis'] != 'as-displayed' or not match:
        raise ValueError('Rend Vault Bot Range requires an explicit flat distance in metres.')
    return {'Bot Range': _number(float(match[1]))}


def _bot_state(saved: dict, range_ladders: dict[str, dict[int, float]]) -> tuple[list, dict, dict, dict]:
    owned, levels, tracks = {}, {}, {}
    for row in _index(saved['bots'], 'name').values():
        name = row['name']
        owned[name] = row['unlocked']
        if type(owned[name]) is not bool:
            raise ValueError(f'Invalid Rend bot ownership for {name}.')
        levels[name] = {}
        tracks[name] = []
        for key, component in row['components'].items():
            if 'plusUnlocked' in component:
                continue
            label = 'Damage R.' if key == 'Damage Reduction' else key
            level = _level(component['level'])
            levels[name][label] = level
            if key == 'Range' and owned[name] and range_ladders:
                try:
                    value = range_ladders[name][level]
                except KeyError as exc:
                    raise ValueError(f'Rend bot range catalog lacks {name} level {level}.') from exc
                tracks[name].append(BotUpgradeSnapshot(name, label, level, value, 'm', 'Rend::catalog_bot_range'))
            else:
                tracks[name].append(BotUpgradeSnapshot(name, label, level, None, None, 'Rend::botPresets'))
    return [name for name, unlocked in owned.items() if unlocked], owned, levels, tracks


@dataclass(frozen=True)
class RendSnapshot:
    accounts: dict[str, AccountState]
    provenance: dict


def load_rend_snapshot(path: Path) -> RendSnapshot:
    """Validate source time, catalog and explicit preset IDs before normalizing."""
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
        return _load(path, payload)
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValueError(f'Incomplete or malformed Rend snapshot: {exc}.') from exc


def _load(path: Path, payload: dict) -> RendSnapshot:
    if payload['schema_version'] != 1:
        raise ValueError('Unsupported Rend snapshot schema.')
    before, after = payload['source_before'], payload['source_after']
    captures = payload['captures']
    selection = payload['presets']
    if set(selection) != set(PRESETS) or any(
        set(entry) != {'workshop', 'cards', 'modules', 'bots'} or any(_level(id_) == 0 for id_ in entry.values())
        for entry in selection.values()
    ):
        raise ValueError('Explicit positive Workshop, card, module and bot IDs are required for both presets.')
    _bracket(before, after, [value for key, value in captures.items() if key != "catalog"])
    catalog = captures['catalog']
    if not catalog['catalogInstalled'] or not catalog['catalogVersion'] or not catalog['gameVersion']:
        raise ValueError('A versioned Rend catalog is required.')
    for key, response in captures.items():
        if key.startswith('catalog_') and any(
            row.get('catalogVersion') != catalog['catalogVersion'] or row.get('gameVersion') != catalog['gameVersion']
            for row in response['results']
        ):
            raise ValueError(f'Mismatched Rend catalog evidence for {key}.')
    labs = _labs(captures['labs'])
    maxima = {
        domain: {row['key']: _level(row['entry']['tracks']['default']['maxLevel'])
                 for row in captures[f'catalog_{domain}']['results']}
        for domain in WORKSHOP_DOMAINS
    }
    workshop, enhancements = _workshop(captures['workshopPresets'], maxima, selection)
    weapons, uw_tracks, uw_plus = _weapons(captures['uw'])
    cards, card_presets, card_slots = _cards(captures['cards'], labs, selection)
    relics = {}
    for row in captures['relics']['data']['bonuses']:
        name = RELIC_NAMES.get(row['name'], row['name'])
        unit = row.get('unit')
        if unit in ('%', 's', 'm'):
            value = _number(row['value'])
            relics[name] = value / 100 if unit == '%' else value
    summary = captures['summary']['summary']
    tiers = captures['dissonance']
    highest = _level(tiers['state']['maxUnlockedTier'])
    farming_tier = _level(payload['farming_tier'])
    if not 1 <= farming_tier <= highest:
        raise ValueError('Configured Rend farming tier is outside the unlocked range.')
    tier_records = {f"Tier {r['tier']}": r['highestWave'] for r in captures['tierRecords']['data']['perTier']}
    dissonance = {f"Tier {row['tier']}": {
        category: channel['bestWave'] for key, category in DISSONANCE_CHANNELS.items()
        if (channel := row['channels'][key]).get('bestWave') is not None
    } for row in tiers['tiers']}
    guardian_tracks = {
        row['name'].removesuffix(' Chip'): [
            GuardianTrackSnapshot(row['name'].removesuffix(' Chip'), v['track'], v['level'], v['value'],
                                  {'percentage-points': '%', 'seconds': 's'}.get(v.get('unit'), v.get('unit')))
            for v in row['values'] if v.get('basis') == 'base' and v.get('value') is not None
        ] for row in _entities(captures['guardians']) if row['meta'].get('equipped') is True
    }
    range_ladders = _bot_range_ladders(captures)
    vault = _vault_bot_range(captures)
    bot_presets = _index(captures['botPresets']['data']['presets'], 'id')
    module_presets = _index(captures['modulePresets']['data'], 'id')
    setups = {
        name: _modules(module_presets[ids['modules']], captures[f'{name}.module_slots'],
                       captures[f'{name}.module_copies'], ids['modules'])
        for name, ids in selection.items()
    }
    module_selections = {name: setup[1] for name, setup in setups.items()}
    provenance = {'kind': 'Rend', 'profile_id': before['profile']['id'], 'data_at': before['freshness']['dataAt'],
                  'server_version': before['serverVersion'], 'catalog_version': catalog['catalogVersion'],
                  'game_version': catalog['gameVersion'], 'save_kind': before['source']['kind'],
                  'presets': selection, 'farming_tier': farming_tier,
                  'applied_vault_effects': dict(vault),
                  'unmapped_inputs': ['Vault combat stat stacking', 'per-preset lab sliders',
                                      'guardian preset selection', 'live UW enablement']}
    if not vault:
        provenance['unmapped_inputs'].append('Vault Bot Range')
    if not range_ladders:
        provenance['unmapped_inputs'].append('Rend bot range ledgers')
    accounts = {}
    for name in PRESETS:
        systems, _, inventory = setups[name]
        bots, bot_unlocks, bot_upgrades, bot_tracks = _bot_state(bot_presets[selection[name]['bots']], range_ladders)
        accounts[name] = AccountState(
            ids_path=path, labs=labs, lab_adjusters={}, workshop=workshop,
            workshop_enhancements=TableSnapshot([], []), workshop_enhancement_tracks=enhancements,
            ultimate_weapons=weapons, uw_tracks=uw_tracks, uw_plus_tracks=uw_plus,
            relics=relics, vault=vault, bots=bots, bot_unlocks=bot_unlocks, bot_upgrades=bot_upgrades,
            bot_upgrade_tracks=bot_tracks, guardians=TableSnapshot([], []), guardian_tracks=guardian_tracks,
            player_meta={'Tourney League': summary['league'], 'Farming Tier': f'Tier {farming_tier}'},
            tier_progression_waves=tier_records,
            highest_tier_unlocked_number=highest, highest_tier_unlocked_label=f'Tier {highest}',
            theme_song_coin_multiplier=_number(captures['relicThemes']['data']['theme']['multiplier']),
            cards_inventory=cards, card_slots_unlocked=card_slots, card_presets=card_presets,
            module_system_state=systems, module_presets=module_selections, modules_inventory=inventory,
            perk_presets={}, perk_preset_namespace_class='canonical', active_perk_preset=None,
            active_card_preset=name, active_module_preset=name, default_preset=name, raw_sections={},
            dissonance_pbs_by_tier=dissonance, source_kind='Rend',
        )
    return RendSnapshot(accounts=accounts, provenance=provenance)
