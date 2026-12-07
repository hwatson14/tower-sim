"""Cold adapter for explicitly selected Rend module presets.

No account data is persisted. Raw observed rolls (including locked rolls) remain
separate from modeled effects. An absent module is explicit, not missing data.
"""
from dataclasses import replace
import math
from .compiled_account import _timestamp, _level, from_rend_batches
from .compiled_modules import ROLES, UNIQUE_RANKS, ALIASES
from .compiled_composition import enhancement, slot, vault, ws
from .compiled_level_model import effect, level, uw


def bind_rend_build(catalog, tables, catalog_batches, presets, modules, *,
                    preset_id, source_before, source_after):
    """Bind saved catalog levels and a selected module preset from one Rend save.

    Inputs are raw source-info, catalog-entry, modulePresets and progression-get
    results. Runtime activation, aggregate relic effects and other missing
    inputs are still explicit at compile time.
    """
    if (tables.catalog_version, tables.game_version) != (catalog.version, catalog.game_version):
        raise ValueError('module tables and account catalog version mismatch')
    batches = tuple(catalog_batches)
    profile_id, start, end = _rend_capture((*batches, presets, modules), source_before, source_after)
    snapshot = from_rend_batches(catalog, batches, before_data_at=start,
                                 after_data_at=end, profile_id=profile_id)
    expected = _preset_module_ids(presets, preset_id)
    module_inputs = bind_rend_modules(tables, modules, expected, profile_id=profile_id,
                                     preset_id=preset_id, before_data_at=start, after_data_at=end)
    levels = dict(snapshot.levels)
    for role in ROLES:
        for name in ('primary', 'assist', 'multiplierEfficiency', 'substatEfficiency'):
            track = slot(role, name)
            _merge_level(levels, track, module_inputs.pop(level(track)))
    return replace(snapshot, levels=levels, module_preset_id=preset_id, module_inputs=module_inputs)


def _rend_capture(responses, source_before, source_after):
    profile_id = source_before.get('profile', {}).get('id')
    before = source_before.get('source', {})
    after = source_after.get('source', {})
    if not profile_id or profile_id != source_after.get('profile', {}).get('id'):
        raise ValueError('Rend source profile mismatch')
    version = source_before.get('serverVersion')
    if not version or version != source_after.get('serverVersion'):
        raise ValueError('Rend server changed during account collection')
    for info in (source_before, source_after):
        connection = info.get('connection', {})
        if connection.get('authenticated') is not True or connection.get('accountDataReadable') is not True:
            raise ValueError('Rend source bracket requires authenticated readable account data')
    source_identity = (before.get('kind'), before.get('path'))
    if not all(source_identity) or source_identity != (after.get('kind'), after.get('path')):
        raise ValueError('Rend save source changed during account collection')
    opened, closed = (_timestamp(source['readAt']) for source in (before, after))
    for response in responses:
        source = response.get('source', {})
        if response.get('profile', {}).get('id') != profile_id or (
            source.get('kind'), source.get('path')
        ) != source_identity:
            raise ValueError('Rend result does not belong to the bracketed profile and save source')
        if not opened <= _timestamp(source['readAt']) <= closed:
            raise ValueError('Rend result was read outside the save bracket')

    start = source_before['freshness']['dataAt']
    end = source_after['freshness']['dataAt']
    if _timestamp(start) != _timestamp(end):
        raise ValueError('Rend save changed during account collection')
    return profile_id, start, end


def _merge_level(levels, track, value):
    if track in levels and levels[track] != value:
        raise ValueError(f'conflicting saved level: {track}')
    levels[track] = value


def _preset_module_ids(presets, preset_id):
    if presets.get('path') != 'modulePresets' or not isinstance(presets.get('data'), list):
        raise ValueError('modulePresets result required')
    if _level(preset_id) == 0:
        raise ValueError('explicit positive module preset ID required')
    matches = [preset for preset in presets['data'] if preset.get('id') == preset_id]
    if len(matches) != 1:
        raise ValueError('selected module preset is missing or ambiguous')
    preset = matches[0]
    expected = {}
    for side in ('primary', 'assist'):
        copies = preset.get(side + 'Modules')
        ids = preset.get(side + 'ModuleIds')
        if not isinstance(copies, list) or not isinstance(ids, list):
            raise ValueError(f'missing {side} module preset identities')
        resolved = {}
        for copy in copies:
            role, identity = copy.get('type'), copy.get('id')
            if role not in ROLES or role in resolved or not isinstance(identity, str) or not identity:
                raise ValueError(f'incomplete or duplicate {side} module preset slot identity')
            resolved[role] = identity
        if ids != [copy['id'] for copy in copies]:
            raise ValueError(f'{side} module preset identity disagreement')
        expected.update({(role, side): resolved.get(role) for role in ROLES})
    return expected


_PANEL_TRACKS = (
    ('tower.damage', 'Damage', 'Attack', 'power.attack.damage'),
    ('tower.hp', 'Health', 'Defense', 'power.defense.health'),
    ('tower.regen', 'Health Regen', 'Defense', 'power.defense.healthRegen'),
    ('tower.attack_speed', 'Attack Speed', 'Attack', 'power.attack.attackSpeed'),
)
TOURNAMENT_PANEL_OUTPUTS = tuple(row[0] for row in _PANEL_TRACKS)
TOURNAMENT_CHAIN_LIGHTNING_OUTPUTS = (
    *(effect(uw('Chain Lightning', track)) for track in ('Damage', 'Quantity', 'Chance %')),
    'module.core.assist.raw.Chain Lightning - Damage',
    'module.core.effective.Chain Lightning - Damage',
    'module.core.effective.Chain Lightning - Quantity',
    'module.core.effective.Chain Lightning - Chance',
    'module.core.main_factor',
    'cl.quantity', 'cl.chance_pct', 'cl.multiplier', 'cl.damage_per_hit',
)
_CL_DAMAGE_VAULT_NODES = (
    'power.ultimateWeapons.ultimateDamage', 'power.ultimateWeapons.chainLightningDamage',
)


def bind_rend_tournament_start(catalog, tables, catalog_batches, presets, modules, *,
                               preset_id, workshop_presets, cards, relics, vault_state, dissonance,
                               workshop_preset_id, card_preset_id, source_before, source_after,
                               zero_vault_assumptions=(), chain_lightning_enabled=None,
                               chain_lightning_apply_ultimate_relic=False):
    """Bind the panel and optional pre-crit Chain Lightning tournament-start damage term.

    Before perks or transient buffs, with Rend's tournament Dissonance model.
    A Vault node missing from both Rend views needs an explicit zero assumption.
    The optional ultimate relic multiplier is a sensitivity assumption.
    """
    _rend_capture((workshop_presets, cards, relics, vault_state, dissonance), source_before, source_after)
    snapshot = bind_rend_build(catalog, tables, catalog_batches, presets, modules,
                               preset_id=preset_id, source_before=source_before, source_after=source_after)
    if tuple(x.get('path') for x in (workshop_presets, cards, relics, vault_state)) != (
        'workshopPresets', 'cardTracker', 'relicsData', 'vault'
    ):
        raise ValueError('wrong Rend section for tournament panel')
    workshop = _one_row(workshop_presets['data'], 'id', _level(workshop_preset_id), 'workshop preset')
    card_preset = _one_row(cards['data']['presets'], 'id', _level(card_preset_id), 'card preset')
    equipped = card_preset['equippedCards']
    ids = card_preset['equippedCardIds']
    if (not isinstance(equipped, list) or any(not isinstance(name, str) or not name for name in equipped)
            or not isinstance(ids, list) or len(equipped) != len(ids)
            or len(set(equipped)) != len(equipped) or card_preset['cardCount'] != len(equipped)):
        raise ValueError('incomplete saved card preset')
    if relics['data'].get('isStacking') is not True:
        raise ValueError('stacked relic bonuses are required for tournament panel')
    relic_bonuses = relics['data']['bonuses']
    saved_vault = vault_state['data']['v29']['levels']
    if not isinstance(saved_vault, dict):
        raise ValueError('invalid Rend Vault levels')

    levels = dict(snapshot.levels)
    modifiers = {}
    assumptions = set(zero_vault_assumptions)
    used_assumptions = set()

    def bind_vault(key):
        track = vault(key)
        if key in saved_vault:
            _merge_level(levels, track, _level(saved_vault[key]))
        if track not in levels:
            if key not in assumptions:
                raise ValueError(f'Vault level is missing: {key}')
            levels[track] = 0
            used_assumptions.add(key)
        return levels[track]

    def relic_percent(name):
        bonus = _one_row(relic_bonuses, 'name', name + ' Bonus', 'relic bonus')
        if bonus.get('unit') != '%' or type(bonus.get('value')) not in (int, float) or not math.isfinite(bonus['value']):
            raise ValueError(f'expected numeric percentage relic bonus: {name}')
        return bonus['value']

    def dissonance_factor(channel):
        row = _one_row(dissonance['channels'], 'channel', channel, 'Dissonance channel')
        factor = row.get('tournamentMultiplier')
        if type(factor) not in (int, float) or not math.isfinite(factor) or factor < 1:
            raise ValueError(f'invalid Rend tournament Dissonance factor: {channel}')
        return factor

    for output, name, domain, key in _PANEL_TRACKS:
        for rows, label, track in (
            (workshop[domain.lower()], name, ws(domain, name)),
            (workshop['workshopPlus'], name + ' +', enhancement(name + ' +')),
        ):
            row = _one_row(rows, 'name', label, 'saved workshop track')
            _merge_level(levels, track, _level(row['level']))
        bind_vault(key)
        modifiers[output + '.relic_bonus_pp'] = relic_percent(name)
        modifiers[output + '.runtime_factor'] = 1
        modifiers[f'card.{name}.equipped'] = int(name in equipped)
    if dissonance.get('available') is not True:
        raise ValueError('Rend tournament Dissonance channels are required')
    for output, channel in (('tower.damage', 'damage'), ('tower.hp', 'health')):
        modifiers[output + '.dissonance_factor'] = dissonance_factor(channel)
    if chain_lightning_enabled is not None:
        if type(chain_lightning_enabled) is not bool or type(chain_lightning_apply_ultimate_relic) is not bool:
            raise ValueError('Chain Lightning activation and the relic assumption must be boolean')
        for key in _CL_DAMAGE_VAULT_NODES:
            if bind_vault(key) != 0:
                raise ValueError(f'active Chain Lightning damage Vault stacking not yet verified: {key}')
        relic_factor = 1 + relic_percent('Ultimate Damage') / 100 if chain_lightning_apply_ultimate_relic else 1
        modifiers.update({
            'cl.enabled': int(chain_lightning_enabled),
            'cl.quantity.other_additive': 0,
            'cl.chance_pct.other_additive': 0,
            'cl.multiplier.other_additive': 0,
            'cl.multiplier.other_factor': relic_factor * dissonance_factor('ultDamage'),
        })
    elif chain_lightning_apply_ultimate_relic:
        raise ValueError('the ultimate relic assumption requires Chain Lightning replay')
    if assumptions != used_assumptions:
        raise ValueError('zero Vault assumptions must name only missing panel nodes')
    return replace(snapshot, levels=levels), modifiers


def _one_row(rows, field, value, label):
    if not isinstance(rows, list):
        raise ValueError(f'missing {label} records')
    matches = [row for row in rows if row.get(field) == value]
    if len(matches) != 1:
        raise ValueError(f'missing or ambiguous {label}: {value}')
    return matches[0]


def bind_rend_modules(tables, response, expected_modules, *, profile_id, preset_id,
                      before_data_at, after_data_at):
    """Return graph inputs for module slots, raw rolls and unique-effect caps.

    expected_modules must come from the same save's modulePresets result, keyed
    by (slot type, primary/assist), with a storage ID or explicit None per slot.
    Other account levels (including lab research) must be bound separately.
    """
    if _timestamp(before_data_at)!=_timestamp(after_data_at):raise ValueError('save changed during module collection')
    if response.get('profile',{}).get('id')!=profile_id or response.get('modulePreset',{}).get('id')!=preset_id:
        raise ValueError('profile or module preset mismatch')
    if set(expected_modules)!={(r,s) for r in ROLES for s in ('primary','assist')}:
        raise ValueError('explicit module presence required for each slot')
    entities=[e for group in response['results'] for e in group['entities']]
    slots={};copies={}
    for e in entities:
        if e['domain']=='moduleSlot':
            if e['key'] in slots:raise ValueError('duplicate slot entity')
            slots[e['key']]=e
        elif e['domain']=='module' and e.get('meta',{}).get('equipped'):
            if e['key'] in copies:raise ValueError('duplicate equipped module entity')
            copies[e['key']]=e
    if set(slots)!=set(ROLES):raise ValueError('incomplete module slot response')
    expected=[x for x in expected_modules.values() if x is not None]
    if len(set(expected))!=len(expected) or set(expected)!=set(copies):raise ValueError('equipped module identity coverage mismatch')
    state={}
    for role in ROLES:
        pre='module.'+role.lower();entity=slots[role];meta=entity['meta']
        tracks={t['track']:_level(t['level']) for t in entity['tracks']}
        unlocked=meta.get('assistUnlocked')
        if not isinstance(unlocked,bool):raise ValueError('unknown assist unlock state')
        if not unlocked:
            if expected_modules[role,'assist'] is not None:raise ValueError('equipped assist in locked slot')
            for k in ('assist','multiplierEfficiency','substatEfficiency'):
                if tracks.get(k,0)!=0:raise ValueError('unexpected locked assist state')
                tracks[k]=0
            rank=0
        else:
            cap=meta.get('assistUniqueEffectBoost')
            if cap not in UNIQUE_RANKS[1:]:raise ValueError('unknown assist unique rarity cap')
            rank=UNIQUE_RANKS.index(cap)
        state[pre+'.assist_unique_rank']=rank
        for key in ('primary','assist','multiplierEfficiency','substatEfficiency'):
            if key not in tracks:raise ValueError(f'missing slot track {role}/{key}')
            state[level(slot(role,key))]=tracks[key]
        for side in ('primary','assist'):
            p=f'{pre}.{side}';identity=expected_modules[role,side];lv=tracks[side]
            for i in range(1,9):
                state[f'{p}.roll.{i}.id']=state[f'{p}.roll.{i}.value']=0
            if identity is None:
                state[p+'.module_id']=state[p+'.rarity_id']=0
                continue
            module=copies[identity];m=module['meta']
            if m.get('type')!=role or m.get('equippedSlot')!=side or m.get('effectiveLevel')!=lv or lv<1:
                raise ValueError('module slot/operating level mismatch')
            state[p+'.module_id']=tables.module_id(role,module['name'])
            state[p+'.rarity_id']=tables.rarity_id(m['rarity'])
            rolls=m.get('subModuleEffects')
            if not isinstance(rolls,list):raise ValueError('missing raw roll inventory')
            used=set()
            for r in rolls:
                i=_level(r['slot'])
                if i<1 or i>8 or i in used:raise ValueError('invalid or duplicate roll slot')
                used.add(i)
                if r.get('active') is not (lv>=tables.unlock_levels[i-1]):raise ValueError('roll unlock threshold disagreement')
                name=ALIASES.get(r['name'],r['name']);code=tables.roll_id(role,name)
                value=r.get('value');unit=r.get('unit');kind=tables.roll_units[role,name]
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError('missing raw roll value')
                allowed={'percent':('%','percent'),'seconds':('s','seconds'),'flat':(None,'','x','m','°','flat'),'count':(None,'','count')}[kind]
                if unit is None and (role, name) in {('Cannon', 'Attack Speed'), ('Armor', 'Death Defy')}:
                    # These Rend 1.8.4 fields omit units. Death Defy is stored as a
                    # fraction. Require a same-rarity KB anchor before accepting it.
                    anchor = tables.legacy_rolls.get((role, name, r.get('rarity')))
                    normalized = value * 100 if name == 'Death Defy' else value
                    if anchor is not None and math.isclose(normalized, anchor, rel_tol=0, abs_tol=1e-9):
                        value, unit = normalized, '%'
                if unit not in allowed:raise ValueError(f'roll unit mismatch {role}/{name}: {unit}')
                state[f'{p}.roll.{i}.id']=code;state[f'{p}.roll.{i}.value']=value
    return state
