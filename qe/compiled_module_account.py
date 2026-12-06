"""Cold adapter for explicitly selected Rend module presets.

No account data is persisted. Raw observed rolls (including locked rolls) remain
separate from modeled effects. An absent module is explicit, not missing data.
"""
import math
from .compiled_account import _timestamp, _level
from .compiled_modules import ROLES, UNIQUE_RANKS, ALIASES
from .compiled_composition import slot
from .compiled_level_model import level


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
