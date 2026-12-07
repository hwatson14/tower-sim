"""Module curve, roll activation, unique interactions and snapshot adapter."""
import os
from pathlib import Path
import numpy as np
import pytest
from qe.compiled_catalog import Catalog
from qe.compiled_modules import ModuleTables, ROLES, build_module_model
from qe.compiled_module_account import (
    TOURNAMENT_CHAIN_LIGHTNING_OUTPUTS, bind_rend_build, bind_rend_modules, bind_rend_tournament_start,
)
from qe.compiled_composition import slot, vault, ws
from qe.compiled_level_model import compile_account, effect, level, lab, uw
from qe.compiled_timing import CHRONO_FIELD_REPLAY_OUTPUTS, PackageEvent, trace_chrono_field

ROOT=Path(__file__).resolve().parents[2]
STAMP='2026-12-07T00:00:00Z'


@pytest.fixture(scope='module')
def tables():
    if os.getenv('TOWERSIM_TEST_CATALOG_DIR'):
        return ModuleTables.load(Path(os.environ['TOWERSIM_TEST_CATALOG_DIR'])/'module-mechanics.json')
    return ModuleTables.load(ROOT/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')


@pytest.fixture(scope='module')
def catalog():
    if os.getenv('TOWERSIM_TEST_CATALOG_DIR'):
        d = Path(os.environ['TOWERSIM_TEST_CATALOG_DIR'])
        return Catalog.load(d / 'index.json', d / 'ladders.json')
    d = ROOT / 'kb/global-rules/tables'
    index = d / 'rend-catalog-index-v1.8.4.json'
    return Catalog.load_many(index, sorted(p for p in d.glob('rend-*-v1.8.4.json') if p != index))


@pytest.fixture(scope='module')
def engine(catalog, tables):
    return build_module_model(catalog, tables)


def session(engine,outputs,changes):
    required=set(engine._order(outputs)) & engine.inputs.keys()
    # Synthetic neutral fixture only, not a production input default policy.
    state={k:1. if engine.inputs[k].unit=='x' else 0. for k in required}
    state.update({k:v for k,v in changes.items() if k in required})
    return engine.compile(state,outputs)


def equipped(tables,role,side,name,rarity,lv):
    p=f'module.{role.lower()}.{side}'
    return {p+'.module_id':tables.module_id(role,name),p+'.rarity_id':tables.rarity_id(rarity),level(slot(role,side)):lv}


def roll(tables,role,side,i,name,value):
    p=f'module.{role.lower()}.{side}.roll.{i}'
    return {p+'.id':tables.roll_id(role,name),p+'.value':value}


def test_curve_rend_rounded_anchors(tables):
    # Reference values returned separately by Rend next-upgrades, catalog 1.8.4.
    # The old curve is not exact to all last displayed digits.
    anchors=[('Cannon','Ancestral 1 Star',200,16.85),('Armor','Ancestral 3 Star',201,18.29),
             ('Armor','Ancestral 2 Star',173,11.63),('Generator','Ancestral 1 Star',201,2.12),
             ('Generator','Ancestral 5 Star',173,1.96),('Core','Ancestral 5 Star',201,25.36),
             ('Core','Ancestral 3 Star',201,23.73),('Core','Ancestral 3 Star',171,15.33)]
    for r,rarity,l,expected in anchors:assert tables.main(r,rarity,l)==pytest.approx(expected,abs=.011)
    with pytest.raises(ValueError):tables.main('Armor','Ancestral',-1)
    assert tables.roll_id('Armor', 'Thorn Damage') == tables.roll_id('Armor', 'Thorns Damage')
    assert tables.legacy_rolls['Armor', 'Thorns Damage', 'Ancestral'] == 10


def test_operating_slot_unlock_and_assist_scaling(engine,tables):
    state=equipped(tables,'Armor','primary','Sharp Fortitude','Ancestral 3 Star',200)|equipped(tables,'Armor','assist','Negative Mass Projector','Ancestral 2 Star',173)
    state|=roll(tables,'Armor','primary',1,'Health Regen',400)|roll(tables,'Armor','primary',7,'Defense',8)|roll(tables,'Armor','primary',8,'Wall Health',120)
    state|=roll(tables,'Armor','assist',1,'Health Regen',400)|roll(tables,'Armor','assist',7,'Defense',8)
    state|={level(slot('Armor','substatEfficiency')):10,level(slot('Armor','multiplierEfficiency')):5,'module.armor.assist_unique_rank':1}
    outputs=['module.armor.effective.Health Regen','module.armor.effective.Defense','module.armor.effective.Wall Health','module.armor.main_factor']
    s=session(engine,outputs,state);r=s.calculate()
    assert r[outputs[0]]==440 and r[outputs[1]]==0 and r[outputs[2]]==0
    assert r[outputs[3]]==pytest.approx(tables.main('Armor','Ancestral 3 Star',200)*(1+.05*(tables.main('Armor','Ancestral 2 Star',173)-1)))
    assert s.calculate({level(slot('Armor','primary')):201})[outputs[1]]==8
    assert s.calculate({level(slot('Armor','primary')):241})[outputs[2]]==120
    assert s.calculate({level(slot('Armor','assist')):201})[outputs[1]]==pytest.approx(.8)
    assert s.calculate({level(lab('Assist Module Substats - Armor')):1})[outputs[0]]==444
    with pytest.raises(ValueError):s.calculate({level(lab('Primary Module Bonus - Armor')):1})
    assert s.calculate()==r


def test_current_unique_values_and_swaps(engine,tables):
    state=equipped(tables,'Generator','primary','Black Hole Digestor','Ancestral',201)|equipped(tables,'Generator','assist','Galaxy Compressor','Ancestral',173)
    state|=equipped(tables,'Core','primary','Multiverse Nexus','Ancestral',201)|equipped(tables,'Core','assist','Dimension Core','Ancestral',171)
    state|=equipped(tables,'Armor','primary','Sharp Fortitude','Ancestral',201)
    state|=equipped(tables,'Cannon','primary','Being Annihilator','Ancestral',200)
    state|={'module.generator.assist_unique_rank':1,'module.core.assist_unique_rank':1}
    outputs=['bhd.bonus_per_trigger','gcomp.reduction','mvn.offset','cl.dc.stack_cap','wall.sharp_fortitude_factor','module.cannon.unique.Being Annihilator.value']
    s=session(engine,outputs,state);r=s.calculate()
    assert list(r.values())==pytest.approx([.1,10,-10,5,2.5,14])
    assert s.calculate({'module.generator.assist_unique_rank':4,'module.core.assist_unique_rank':4})['gcomp.reduction']==20
    assert s.calculate({'module.generator.primary.module_id':tables.module_id('Generator','Project Funding')})['bhd.bonus_per_trigger']==0
    assert s.calculate({'module.core.primary.module_id':tables.module_id('Core','Primordial Collapse')})['mvn.offset']==0
    with pytest.raises(ValueError):s.calculate({'module.generator.assist.module_id':tables.module_id('Generator','Black Hole Digestor')})


def test_core_substats_feed_level_driven_weapon_math(engine,tables):
    state=equipped(tables,'Core','primary','Dimension Core','Ancestral',201)
    state|=roll(tables,'Core','primary',1,'Chain Lightning - Chance',15)|roll(tables,'Core','primary',7,'Chain Lightning - Damage',250)|roll(tables,'Core','primary',2,'Golden Tower - Cooldown',-12)
    state|={level(uw('Chain Lightning','Damage')):19,level(uw('Chain Lightning','Chance %')):9,level(uw('Golden Tower','Cooldown')):18,'cl.multiplier.other_factor':1,'cl.multiplier.other_additive':0}
    outputs=['cl.multiplier','cl.chance_pct','gt.period'];s=session(engine,outputs,state);r=s.calculate()
    assert r['cl.multiplier']==pytest.approx((898+250)*tables.main('Core','Ancestral',201))
    assert r['cl.chance_pct']==33.5 and r['gt.period']==108
    r=s.calculate({level(slot('Core','primary')):200});assert r['cl.multiplier']==pytest.approx(898*tables.main('Core','Ancestral',200))


def test_tournament_chain_lightning_replays_locked_assist_across_execution_modes(engine, tables):
    state = equipped(tables, 'Core', 'primary', 'Dimension Core', 'Ancestral 3 Star', 201)
    state |= equipped(tables, 'Core', 'assist', 'Om Chip', 'Ancestral 3 Star', 171)
    state |= roll(tables, 'Core', 'primary', 6, 'Chain Lightning - Quantity', 4)
    state |= roll(tables, 'Core', 'assist', 7, 'Chain Lightning - Damage', 15)
    state |= {
        level(uw('Chain Lightning', 'Damage')): 19,
        level(uw('Chain Lightning', 'Quantity')): 3,
        level(uw('Chain Lightning', 'Chance %')): 9,
        level(slot('Core', 'substatEfficiency')): 34,
        level(lab('Assist Module Substats - Core')): 1,
        level(slot('Core', 'multiplierEfficiency')): 20,
        level(ws('Attack', 'Damage')): 1,
        'cl.enabled': 1,
        'cl.multiplier.other_additive': 0,
        'cl.multiplier.other_factor': 2,
    }
    outputs = TOURNAMENT_CHAIN_LIGHTNING_OUTPUTS + ('tower.damage',)
    compiled = session(engine, outputs, state)
    track = level(slot('Core', 'assist'))
    tested_levels = [171, 200, 201]
    batch = compiled.batch({track: tested_levels})
    for i, operating_level in enumerate(tested_levels):
        delta = {track: operating_level}
        result = compiled.calculate(delta)
        assert result == compiled.calculate_full(delta)
        assert [batch[k][i] for k in result] == pytest.approx(list(result.values()))
        assert result['cl.quantity'] == 8
        assert result['cl.chance_pct'] == 18.5
        raw = 15 if operating_level == 201 else 0
        assert result['module.core.assist.raw.Chain Lightning - Damage'] == raw
        assert result['module.core.effective.Chain Lightning - Damage'] == pytest.approx(raw * .35)
        assert result['cl.damage_per_hit'] == pytest.approx(
            result['tower.damage'] * (898 + raw * .35) * result['module.core.main_factor'] * 2,
        )
    assert compiled.calculate({'cl.enabled': 0})['cl.damage_per_hit'] == 0


def test_tournament_chrono_field_replays_slow_cap_and_package_timing(engine, tables):
    state = equipped(tables, 'Core', 'primary', 'Dimension Core', 'Ancestral', 201)
    state |= equipped(tables, 'Core', 'assist', 'Om Chip', 'Ancestral', 171)
    state |= roll(tables, 'Core', 'primary', 3, 'Chrono Field - Cooldown', -10)
    state |= roll(tables, 'Core', 'primary', 4, 'Chrono Field - Speed Reduction', 15)
    state |= roll(tables, 'Core', 'assist', 2, 'Chrono Field - Speed Reduction', 15)
    state |= roll(tables, 'Core', 'assist', 5, 'Chrono Field - Duration', 10)
    state |= roll(tables, 'Core', 'assist', 6, 'Chrono Field - Cooldown', -10)
    state |= {
        level(uw('Chrono Field', 'Duration')): 15,
        level(uw('Chrono Field', 'Cooldown')): 12,
        level(uw('Chrono Field', 'Slow %')): 10,
        level(lab('Chrono Field Duration')): 30,
        level(lab('Chrono Field Damage Reduction')): 1,
        level(lab('Chrono Field Reduction %')): 30,
        level(slot('Core', 'substatEfficiency')): 34,
        level(lab('Assist Module Substats - Core')): 1,
        'cf.enabled': 1,
    }
    compiled = session(engine, CHRONO_FIELD_REPLAY_OUTPUTS, state)
    values = compiled.calculate()
    assert (values['cf.duration'], values['cf.period'], values['cf.dr_pct']) == pytest.approx((53.5, 46.5, 25))
    assert (values['cf.slow_uncapped_pct'], values['cf.slow_pct']) == pytest.approx((90.25, 90))
    efficiency = level(slot('Core', 'substatEfficiency'))
    assert compiled.calculate({efficiency: 29})['cf.slow_pct'] == pytest.approx(89.5)
    np.testing.assert_allclose(compiled.batch({efficiency: [29, 34, 36]})['cf.slow_pct'], [89.5, 90, 90])

    packages = [PackageEvent(t) for t in range(35, 300, 35)] + [PackageEvent(2, 'ally')]
    natural = trace_chrono_field(values, 46.5, 300, packages)
    shortened = trace_chrono_field(values | {'gcomp.reduction': 10}, 46.5, 300, packages)
    np.testing.assert_array_equal(natural.windows, [[46.5, 300]])
    np.testing.assert_array_equal(shortened.windows, [[36.5, 300]])
    assert (natural.active_seconds, shortened.active_seconds) == (253.5, 263.5)
    assert trace_chrono_field(compiled.calculate({'cf.enabled': 0}), 46.5, 300, packages) is None


def test_module_batch_parity(engine,tables):
    state=equipped(tables,'Armor','primary','Sharp Fortitude','Ancestral',200)|equipped(tables,'Armor','assist','Negative Mass Projector','Ancestral',173)
    state|=roll(tables,'Armor','primary',7,'Defense',8)|roll(tables,'Armor','assist',1,'Health Regen',400)
    state|={level(slot('Armor','substatEfficiency')):10,level(slot('Armor','multiplierEfficiency')):5,'module.armor.assist_unique_rank':1}
    outputs=['module.armor.main_factor','module.armor.effective.Defense','module.armor.effective.Health Regen','wall.sharp_fortitude_factor'];s=session(engine,outputs,state)
    n=1000;rng=np.random.default_rng(417);changes={level(slot('Armor','primary')):rng.integers(160,301,n),level(slot('Armor','substatEfficiency')):rng.integers(2,71,n),'module.armor.assist.roll.1.value':np.linspace(1,400,n)}
    b=s.batch(changes)
    for i in range(n):
        delta={k:v[i] for k,v in changes.items()};f=s.calculate_full(delta);assert s.calculate(delta)==f
        for k,v in f.items():assert b[k][i]==pytest.approx(v)


def test_rend_module_adapter_preserves_locked_raw_rolls(engine,tables):
    expected={(r,s):None for r in ROLES for s in ('primary','assist')};expected['Armor','primary']='fixture-copy'
    entities=[{'domain':'moduleSlot','key':r,'tracks':[{'track':'primary','level':200}], 'meta':{'assistUnlocked':False}} for r in ROLES]
    module={'domain':'module','key':'fixture-copy','name':'Sharp Fortitude','meta':{'type':'Armor','equipped':True,'equippedSlot':'primary','effectiveLevel':200,'instanceLevel':1,'rarity':'Ancestral','subModuleEffects':[{'slot':7,'name':'Defense','rarity':'Ancestral','value':8,'unit':'%','active':False}]}}
    entities.append(module);response={'profile':{'id':'fixture'},'modulePreset':{'id':1},'results':[{'entities':entities}]}
    kwargs=dict(profile_id='fixture',preset_id=1,before_data_at=STAMP,after_data_at=STAMP)
    state=bind_rend_modules(tables,response,expected,**kwargs)
    assert state['module.armor.primary.roll.7.value']==8
    assert state[level(slot('Armor','primary'))]==200
    s=session(engine,['module.armor.effective.Defense'],state)
    assert s.calculate()['module.armor.effective.Defense']==0
    assert s.calculate({level(slot('Armor','primary')):201})['module.armor.effective.Defense']==8
    module['meta']['effectiveLevel']=201
    with pytest.raises(ValueError):bind_rend_modules(tables,response,expected,**kwargs)
    with pytest.raises(ValueError):bind_rend_modules(tables,response,expected,**(kwargs|{'after_data_at':'2026-12-07T00:01:00Z'}))


@pytest.fixture
def rend_build(catalog):
    profile = {'id': 'fixture'}
    source = {'path': 'fixture-save.json', 'kind': 'primary', 'readAt': STAMP}
    response = {'profile': profile, 'source': source}
    bracket = response | {
        'serverVersion': 'fixture-build', 'freshness': {'dataAt': STAMP},
        'connection': {'authenticated': True, 'accountDataReadable': True},
    }
    entries = [
        ('ultimateWeapon', 'Chain Lightning', 'Damage', 19),
        ('lab', 'Assist Module Substats - Armor', 'default', 0),
    ]
    batch = response | {'results': [
        {'available': True, 'domain': domain, 'key': key, 'catalogVersion': catalog.version,
         'gameVersion': catalog.game_version, 'account': {'tracks': [{'track': track, 'levelInSave': n}]}}
        for domain, key, track, n in entries
    ]}
    presets = response | {'path': 'modulePresets', 'data': [{
        'id': 7, 'primaryModules': [{'id': 'armor-copy', 'type': 'Armor'}],
        'primaryModuleIds': ['armor-copy'], 'assistModules': [], 'assistModuleIds': [],
    }]}
    entities = [
        {'domain': 'moduleSlot', 'key': role, 'tracks': [{'track': 'primary', 'level': 201}],
         'meta': {'assistUnlocked': False}}
        for role in ROLES
    ]
    entities.append({
        'domain': 'module', 'key': 'armor-copy', 'name': 'Sharp Fortitude', 'meta': {
            'type': 'Armor', 'equipped': True, 'equippedSlot': 'primary', 'effectiveLevel': 201,
            'rarity': 'Ancestral', 'subModuleEffects': [
                {'slot': 7, 'name': 'Defense', 'value': 8, 'unit': '%', 'active': True},
            ],
        },
    })
    modules = response | {'modulePreset': {'id': 7}, 'results': [{'entities': entities}]}
    return dict(catalog_batches=[batch], presets=presets, modules=modules, preset_id=7,
                source_before=bracket, source_after=bracket)


def test_bind_rend_build_compiles_levels_and_selected_module_state(catalog, tables, engine, rend_build):
    snapshot = bind_rend_build(catalog, tables, **rend_build)
    assert (snapshot.profile_id, snapshot.module_preset_id) == ('fixture', 7)
    damage = effect(uw('Chain Lightning', 'Damage'))
    defense = 'module.armor.effective.Defense'
    session = compile_account(engine, snapshot, [damage, defense], modifiers={})
    assert session.calculate() == {damage: 898, defense: 8}
    assert session.calculate({level(slot('Armor', 'primary')): 200})[defense] == 0
    with pytest.raises(ValueError, match='override a captured module input'):
        compile_account(engine, snapshot, [defense], modifiers={'module.armor.primary.module_id': 0})


def test_bind_rend_build_refuses_mixed_capture_or_unresolved_preset(catalog, tables, rend_build):
    after = rend_build['source_after'] | {'freshness': {'dataAt': '2026-12-07T00:00:01Z'}}
    with pytest.raises(ValueError, match='save changed'):
        bind_rend_build(catalog, tables, **(rend_build | {'source_after': after}))

    modules = rend_build['modules']
    stale = modules | {'source': modules['source'] | {'readAt': '2026-12-06T23:59:59Z'}}
    with pytest.raises(ValueError, match='outside the save bracket'):
        bind_rend_build(catalog, tables, **(rend_build | {'modules': stale}))

    with pytest.raises(ValueError, match='selected module preset is missing'):
        bind_rend_build(catalog, tables, **(rend_build | {'preset_id': 8}))


def test_unitless_rend_rolls_require_matching_module_anchors(catalog, tables, rend_build):
    armor = rend_build['modules']['results'][0]['entities'][-1]
    rolls = armor['meta']['subModuleEffects']
    rolls.append({'slot': 6, 'name': 'Death Defy', 'rarity': 'Ancestral', 'value': 0.05, 'active': True})
    snapshot = bind_rend_build(catalog, tables, **rend_build)
    assert snapshot.module_inputs['module.armor.primary.roll.6.value'] == 5
    rolls[-1]['value'] = 0.08
    with pytest.raises(ValueError, match='roll unit mismatch'):
        bind_rend_build(catalog, tables, **rend_build)


def test_attack_speed_module_roll_stops_unverified_composition(engine, tables):
    output = 'tower.attack_speed'
    state = equipped(tables, 'Cannon', 'primary', 'Death Penalty', 'Ancestral', 200)
    state |= roll(tables, 'Cannon', 'primary', 7, 'Attack Speed', 3)
    compiled = session(engine, [output], state)
    assert compiled.calculate()[output] > 0
    with pytest.raises(ValueError, match='active Attack Speed module roll'):
        compiled.calculate({level(slot('Cannon', 'primary')): 201})


def test_tournament_panel_binds_selected_preset_and_rend_tournament_factors(catalog, tables, rend_build):
    info = rend_build['source_before']
    source = {'profile': info['profile'], 'source': info['source']}
    attack = [{'name': 'Damage', 'level': 3}, {'name': 'Attack Speed', 'level': 4}]
    defense = [{'name': 'Health', 'level': 5}, {'name': 'Health Regen', 'level': 6}]
    labels = [row['name'] for row in attack + defense]
    selected = {'id': 2, 'attack': attack, 'defense': defense,
                'workshopPlus': [{'name': name + ' +', 'level': 1} for name in labels]}
    vault_levels = {'power.attack.damage': 1, 'power.defense.health': 1, 'power.defense.healthRegen': 1}
    case = rend_build | {
        'workshop_presets': source | {'path': 'workshopPresets', 'data': [{'id': 1}, selected]},
        'cards': source | {'path': 'cardTracker', 'data': {'presets': [
            {'id': 4, 'equippedCards': ['Damage'], 'equippedCardIds': [1], 'cardCount': 1},
        ]}},
        'relics': source | {'path': 'relicsData', 'data': {'isStacking': True, 'bonuses': [
            {'name': name + ' Bonus', 'unit': '%', 'value': 7} for name in labels
        ]}},
        'vault_state': source | {'path': 'vault', 'data': {'v29': {'levels': vault_levels}}},
        'dissonance': source | {'available': True, 'channels': [
            {'channel': 'damage', 'tournamentMultiplier': 1.25},
            {'channel': 'health', 'tournamentMultiplier': 1.5},
        ]},
        'workshop_preset_id': 2, 'card_preset_id': 4,
    }
    with pytest.raises(ValueError, match='Vault level is missing'):
        bind_rend_tournament_start(catalog, tables, **case)
    case['zero_vault_assumptions'] = ['power.attack.attackSpeed']
    snapshot, modifiers = bind_rend_tournament_start(catalog, tables, **case)
    assert snapshot.levels[ws('Attack', 'Damage')] == 3
    assert snapshot.levels[ws('Defense', 'Health Regen')] == 6
    assert snapshot.levels[vault('power.attack.attackSpeed')] == 0
    assert modifiers['tower.damage.dissonance_factor'] == 1.25
    assert modifiers['tower.hp.dissonance_factor'] == 1.5
    assert modifiers['tower.regen.relic_bonus_pp'] == 7
    assert modifiers['card.Damage.equipped'] == 1 and modifiers['card.Health.equipped'] == 0

    case['relics']['data']['bonuses'].append({'name': 'Ultimate Damage Bonus', 'unit': '%', 'value': 39})
    case['dissonance']['channels'].append({'channel': 'ultDamage', 'tournamentMultiplier': 3})
    case['chain_lightning_enabled'] = True
    case['zero_vault_assumptions'] += ['power.ultimateWeapons.ultimateDamage', 'power.ultimateWeapons.chainLightningDamage']
    _, cl = bind_rend_tournament_start(catalog, tables, **case)
    assert cl['cl.enabled'] == 1 and cl['cl.multiplier.other_factor'] == 3
    alternative = case | {'chain_lightning_apply_ultimate_relic': True}
    _, cl = bind_rend_tournament_start(catalog, tables, **alternative)
    assert cl['cl.multiplier.other_factor'] == pytest.approx(3 * 1.39)
    vault_levels['power.ultimateWeapons.ultimateDamage'] = 1
    with pytest.raises(ValueError, match='active Chain Lightning damage Vault stacking'):
        bind_rend_tournament_start(catalog, tables, **case)
