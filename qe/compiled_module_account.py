"""Cold adapter for explicitly selected Rend module presets.

No account data is persisted. Raw observed rolls (including locked rolls) remain
separate from modeled effects. An absent module is explicit, not missing data.
"""
from dataclasses import replace
import math
from .compiled_account import _timestamp, _level, from_rend_batches
from .compiled_modules import ROLES, UNIQUE_RANKS, ALIASES
from .compiled_composition import slot
from .compiled_level_model import level


def bind_rend_build(catalog, tables, catalog_batches, presets, modules, *,
                    preset_id, source_before, source_after):
    """Bind saved catalog levels and a selected module preset from one Rend save.

    Inputs are raw source-info, catalog-entry, modulePresets and progression-get
    results. Runtime activation, aggregate relic effects and other missing
    inputs are still explicit at compile time.
    """
    if (tables.catalog_version, tables.game_version) != (catalog.version, catalog.game_version):
        raise ValueError('module tables and account catalog version mismatch')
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
    batches = tuple(catalog_batches)
    for response in (*batches, presets, modules):
        source = response.get('source', {})
        if response.get('profile', {}).get('id') != profile_id or (
            source.get('kind'), source.get('path')
        ) != source_identity:
            raise ValueError('Rend result does not belong to the bracketed profile and save source')
        if not opened <= _timestamp(source['readAt']) <= closed:
            raise ValueError('Rend result was read outside the save bracket')

    start = source_before['freshness']['dataAt']
    end = source_after['freshness']['dataAt']
    snapshot = from_rend_batches(catalog, batches, before_data_at=start,
                                 after_data_at=end, profile_id=profile_id)
    expected = _preset_module_ids(presets, preset_id)
    module_inputs = bind_rend_modules(tables, modules, expected, profile_id=profile_id,
                                     preset_id=preset_id, before_data_at=start, after_data_at=end)
    levels = dict(snapshot.levels)
    for role in ROLES:
        for name in ('primary', 'assist', 'multiplierEfficiency', 'substatEfficiency'):
            track = slot(role, name)
            value = module_inputs.pop(level(track))
            if track in levels and levels[track] != value:
                raise ValueError(f'conflicting module slot level: {role}/{name}')
            levels[track] = value
    return replace(snapshot, levels=levels, module_preset_id=preset_id, module_inputs=module_inputs)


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
                if unit not in allowed:raise ValueError(f'roll unit mismatch {role}/{name}: {unit}')
                state[f'{p}.roll.{i}.id']=code;state[f'{p}.roll.{i}.value']=value
    return state
