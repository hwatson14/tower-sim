"""Composition tests against source-backed ladder anchors and independent arithmetic."""
import json
import os
from pathlib import Path
import numpy as np
import pytest
from qe.compiled_catalog import Catalog, Track, TrackId
from qe.compiled_composition import build_composed_model, ws, enhancement, card, vault, slot
from qe.compiled_level_model import level, lab


@pytest.fixture(scope='module')
def catalog():
    if os.getenv('TOWERSIM_TEST_CATALOG_DIR'):
        d=Path(os.environ['TOWERSIM_TEST_CATALOG_DIR'])
        return Catalog.load(d/'index.json',d/'ladders.json')
    d=Path(__file__).resolve().parents[2]/'kb/global-rules/tables'
    index=d/'rend-catalog-index-v1.8.4.json'
    return Catalog.load_many(index, sorted(p for p in d.glob('rend-*-v1.8.4.json') if p!=index))


@pytest.fixture(scope='module')
def engine(catalog):
    return build_composed_model(catalog)


def session(engine, outputs, state):
    # Neutral values for a SYNTHETIC fixture only. Production callers must
    # provide explicit inputs; the engine itself never fills missing fields.
    required=set(engine._order(outputs)) & engine.inputs.keys()
    values={k:(1. if engine.inputs[k].unit=='x' else 0.) for k in required}
    values.update({k:v for k,v in state.items() if k in required})
    return engine.compile(values,outputs)


def test_composition_uses_levels_and_separate_mastery_gate(engine):
    s=session(engine,['tower.damage'],{
        level(ws('Attack','Damage')):1, level(lab('Damage')):1,
        level(enhancement('Damage +')):1,level(card('Damage')):7,
        level(lab('Damage Mastery')):9,'card.Damage.equipped':1,
        level(card('Damage','masteryUnlock')):1,
        'tower.damage.relic_bonus_pp':25,level(vault('power.attack.damage')):1,
        'module.cannon.primary_full_multiplier':3.,'module.cannon.assist_full_multiplier':5.,
        'module.cannon.assist_equipped':1,level(slot('Cannon','multiplierEfficiency')):20,
        level(lab('Assist Module Bonus - Cannon')):1,
    })
    expected=5.877*1.02*1.01*4*5*1.25*1.05*3*(1+4*.21)
    assert s.calculate()['tower.damage']==pytest.approx(expected)
    assert s.calculate({'card.Damage.equipped':0})['tower.damage']==pytest.approx(expected/20)
    assert s.calculate({level(card('Damage','masteryUnlock')):0})['tower.damage']==pytest.approx(expected/5)
    assert s.calculate({level(lab('Assist Module Bonus - Cannon')):2})['tower.damage']==pytest.approx(expected*(1+4*.22)/(1+4*.21))
    with pytest.raises(ValueError): s.calculate({level(lab('Damage Mastery')):0})
    with pytest.raises(ValueError): s.calculate({level(card('Damage')):0})
    assert s.calculate()['tower.damage']==pytest.approx(expected)


def test_defense_and_raw_crit_are_distinct(engine):
    s=session(engine,['tower.defense_pct','tower.defense_raw_pct','tower.crit_chance_raw_pct'],{
        level(ws('Defense','Defense Percent')):99,level(lab('Defense %')):50,
        level(card('Extra Defense')):7,'card.Extra Defense.equipped':1,
        level(card('Extra Defense','masteryUnlock')):1,level(lab('Extra Defense Mastery')):9,
        'tower.defense.primary_substat':8,'tower.defense.assist_substat':8,
        'module.armor.assist_equipped':1,level(slot('Armor','substatEfficiency')):20,
        'tower.defense.relic_bonus_pp':20,level(vault('power.defense.defense')):3,
        level(ws('Attack','Critical Chance')):79,'tower.crit_chance.relic_bonus_pp':25,
    })
    r=s.calculate()
    assert r['tower.defense_raw_pct']==pytest.approx(49.5+10+8+1.6+11+7+20+1.5)
    assert r['tower.defense_pct']==98
    assert r['tower.crit_chance_raw_pct']==105


def test_wall_and_regen_share_composed_tower_state(engine):
    s=session(engine,['wall.hp_pre_fort','wall.hp_final','wall.regen'],{
        level(ws('Defense','Health')):1,level(lab('Health')):1,
        level(ws('Defense','Health Regen')):1,level(lab('Health Regen')):1,
        level(ws('Defense','Wall Health')):1,level(lab('Wall Health')):1,
        level(enhancement('Wall Health +')):1,level(lab('Wall Fortification')):49,
        level(lab('Wall Regen')):25,'wall.ratio.primary_substat':20,
        'tower.regen.primary_substat':100,
    })
    b=s.calculate();assert b['wall.hp_pre_fort']==pytest.approx(10*1.03*(20.1+2+20)*1.01/100)
    assert b['wall.hp_final']==pytest.approx(b['wall.hp_pre_fort']*10.8)
    assert b['wall.regen']==pytest.approx(.04*1.03*2*2.5)
    r=s.calculate({level(lab('Wall Regen')):26});assert r['wall.regen']==pytest.approx(b['wall.regen']*260/250)
    assert r['wall.hp_final']==b['wall.hp_final']


def test_overcap_free_upgrades_and_bhd(engine):
    st={level(enhancement('Free Upgrades +')):36,level(card('Free Upgrades')):7,
        'card.Free Upgrades.equipped':1,'module.generator.assist_equipped':1,
        level(slot('Generator','substatEfficiency')):15,level(lab('Assist Module Substats - Generator')):1,
        'bhd.equipped':1,'bhd.bonus_per_trigger':.1,'bhd.roll_events_per_landed_wave':2,'bhd.trigger_count':5}
    for kind in ('Attack','Defense','Utility'):
        name='free_upgrade.'+kind.lower()+'_pct'
        st.update({level(ws('Utility','Free '+kind+' Upgrade')):99,name+'.primary_substat':10,
                   name+'.assist_substat':10,name+'.relic_bonus_pp':20})
    s=session(engine,['free_upgrade.expected_triggers_per_roll','bhd.expected_multiplier','bhd.realized_multiplier'],st)
    count=3*(49.5+10+1.6+10)*1.2*1.36/100
    assert count>3
    r=s.calculate();assert r['free_upgrade.expected_triggers_per_roll']==pytest.approx(count)
    assert r['bhd.expected_multiplier']==pytest.approx(1+.1*2*count)
    assert r['bhd.realized_multiplier']==1.5
    assert s.calculate({'bhd.equipped':0})['bhd.expected_multiplier']==1


def test_distinct_batch_and_incremental_parity(engine):
    s=session(engine,['tower.damage','tower.attack_speed','tower.crit_factor','tower.defense_pct','bhd.expected_multiplier'],{})
    n=1000; rng=np.random.default_rng(23)
    changes={'tower.damage.runtime_factor':np.linspace(1,2,n),level(lab('Damage')):rng.choice([0,1,99,100],n),
             level(enhancement('Damage +')):rng.choice([0,1,60,61],n),
             level(slot('Cannon','substatEfficiency')):rng.choice([0,2,5,34],n),
             'tower.crit_factor.primary_substat':rng.uniform(0,10,n)}
    b=s.batch(changes)
    for i in range(n):
        delta={k:v[i] for k,v in changes.items()}
        full=s.calculate_full(delta)
        assert s.calculate(delta)==full
        for k,v in full.items():assert b[k][i]==pytest.approx(v)
    assert s.calculate()==s.calculate_full()


def test_sparse_lookup_fails_closed(engine):
    s=session(engine,['tower.damage'],{level(ws('Attack','Damage')):1})
    # Rend returned levels 0..199 and a max-level window, not the entire 6000 ladder.
    with pytest.raises(ValueError):s.calculate({level(ws('Attack','Damage')):3000})
    with pytest.raises(ValueError):engine.compile({},['tower.damage'])


def test_secondary_cost_currency_separation(catalog):
    k=slot('Armor','primary'); t=catalog.tracks[k]
    assert t.currency=='shards' and t.secondary_currency=='coins'
    assert t.list_cost(200,202)==20250
    assert t.secondary_list_cost(200,202)==6250000000000000
    s=catalog.engine().compile({k.prefix+'/from_level':200,k.prefix+'/level':201},[k.prefix+'/list_cost',k.prefix+'/secondary_list_cost'])
    b=s.batch({k.prefix+'/level':[201,202]})
    np.testing.assert_array_equal(b[k.prefix+'/list_cost'],[10000,20250])
    np.testing.assert_array_equal(b[k.prefix+'/secondary_list_cost'],[2500000000000000,6250000000000000])
    with pytest.raises(ValueError):t.secondary_list_cost(1,300)


def test_load_many_rejects_mixed_versions_and_duplicates(tmp_path):
    meta={'schema_version':1,'catalog':'rend','catalog_version':'test','game_version':1}
    i=tmp_path/'index'; p=tmp_path/'a'; q=tmp_path/'b'
    i.write_text(json.dumps(dict(meta,domains={'lab':[{'key':'A','tracks':['default']}]})))
    shard=dict(meta,entries=[{'domain':'lab','key':'A','tracks':{'default':{'maxLevel':1,'currency':'coins','levels':[{'level':1,'cost':'2','effectValue':3}]}}}])
    p.write_text(json.dumps(shard));q.write_text(json.dumps(shard))
    assert len(Catalog.load_many(i,[p]).tracks)==1
    with pytest.raises(ValueError):Catalog.load_many(i,[p,q])
    q.write_text(json.dumps(dict(meta,game_version=2,entries=[])))
    with pytest.raises(ValueError):Catalog.load_many(i,[p,q])
