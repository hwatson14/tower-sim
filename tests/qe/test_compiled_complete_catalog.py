"""Completed source coverage, no replacement of original price anchors."""
from pathlib import Path
import json
import numpy as np
import pytest
from qe.compiled_catalog import TrackId
from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_modules import ModuleTables
from qe.compiled_wave import EnemyCurves
from qe.compiled_combat import build_combat_model
from qe.compiled_composition import ws, enhancement, slot
from qe.compiled_level_model import level,lab

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'kb/global-rules/tables'


@pytest.fixture(scope='module')
def complete():
    return load_complete_rend_catalog(BASE)


def test_complete_active_rows_and_retired_copy_prices(complete):
    assert len(complete.tracks)==639
    assert sum(len(t.rows) for t in complete.tracks.values())==58960
    retired=[t for t in complete.tracks.values() if t.pricing_retired]
    assert len(retired)==32
    assert all(t.id.domain=='module' for t in retired)
    assert all(set(range(1,t.max_level+1))<=t.rows.keys() for t in complete.tracks.values() if not t.pricing_retired)
    t=retired[0]
    with pytest.raises(ValueError,match='retired'):t.list_cost(1,2)
    with pytest.raises(ValueError,match='retired'):t.secondary_list_cost(1,2)
    engine=complete.engine()
    assert t.id.prefix+'/list_cost' not in engine.rules
    assert t.id.prefix+'/secondary_list_cost' not in engine.rules


def test_direct_rend_recovered_anchor_and_middle_levels(complete):
    d=complete.tracks[ws('Attack','Damage')]
    assert d.effect(201)==3676.677
    assert d.list_cost(200,201)==650280
    assert d.effect(6000)==71114385
    assert d.list_cost(5999,6000)==5102919181957
    h=complete.tracks[ws('Defense','Health')]
    assert h.effect(201)==144963.1 and h.list_cost(200,201)==617161
    r=complete.tracks[ws('Defense','Health Regen')]
    assert r.effect(201)==1430.1 and r.list_cost(200,201)==617161
    w=complete.tracks[ws('Defense','Wall Health')]
    assert w.list_cost(1,2)==8400003 # original source, not discrepant SDK price
    e=complete.tracks[enhancement('Damage +')]
    assert e.effect(200)==3 and e.list_cost(199,200)==172310000000000000
    assert complete.tracks[enhancement('Land Mine Damage +')].effect(201)==13.06
    for kind in ('Attack','Health'):
        t=complete.tracks[ws('Utility','Enemy '+kind+' Level Skip')]
        assert t.effect(201)==.101
        assert t.effect(699)==.35
        assert t.list_cost(698,699)==4555412346950580000
        assert t.coverage['cost_steps']==699


def test_dual_currency_conflicts_and_unlocked_baselines(complete):
    t=complete.tracks[slot('Core','primary')]
    assert t.list_cost(161,162)==5130
    assert t.secondary_list_cost(161,162)==60000000000000
    assert t.list_cost(200,300)==2680000
    assert t.secondary_list_cost(281,282)==413500000000000000000
    # Do not silently substitute the SDK's different coin curve value.
    assert t.secondary_list_cost(200,300)==sum(int(t.rows[i]['secondaryCost']) for i in range(201,301))
    for role in ('Cannon','Armor','Generator','Core'):
        for name in ('primary','assist','multiplierEfficiency','substatEfficiency'):
            s=complete.tracks[slot(role,name)]
            assert s.pricing_min_level==1
            with pytest.raises(ValueError):s.list_cost(0,1)
            if name.endswith('Efficiency'):
                assert s.effect(1)==1 and s.list_cost(1,2)==15
                assert 'unlock' in s.source
    e=complete.engine()
    k=t.id.prefix
    s=e.compile({k+'/from_level':200,k+'/level':201},[k+'/list_cost',k+'/secondary_list_cost'])
    np.testing.assert_array_equal(s.batch({k+'/level':[201,202,300]})[k+'/list_cost'],[10000,20250,2680000])
    with pytest.raises(ValueError):s.batch({k+'/from_level':[0,200],k+'/level':[1,202]})


def test_complete_data_in_combat_graph_and_batch(complete):
    t=ModuleTables.load(ROOT/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    curves=EnemyCurves.load(ROOT/'kb/enemies/tables')
    e=build_combat_model(complete,t,curves)
    outputs=['tower.damage','tower.hp','tower.regen','wall.hp_final','wall.regen','tower.defense_absolute',
             'els.attack.raw_pct','els.health.raw_pct']
    required=set(e._order(outputs))&e.inputs.keys()
    state={k:1. if e.inputs[k].unit=='x' and not any(v in k for v in ('additive','substat','.roll.')) else 0. for k in required}
    st={level(ws('Attack','Damage')):201,level(ws('Defense','Health')):201,
        level(ws('Defense','Health Regen')):201,level(ws('Defense','Wall Health')):900,
        level(ws('Defense','Defense Absolute')):2500,level(lab('Wall Regen')):25,
        level(ws('Utility','Enemy Attack Level Skip')):600,level(ws('Utility','Enemy Health Level Skip')):650,
        'els.enabled':1}
    state.update({k:v for k,v in st.items() if k in required})
    s=e.compile(state,outputs)
    r=s.calculate()
    assert r['tower.damage']==pytest.approx(3676.677)
    assert r['tower.hp']==pytest.approx(144963.1)
    assert r['tower.regen']==pytest.approx(1430.1)
    assert r['wall.hp_final']==pytest.approx(r['tower.hp']*1.1)
    assert r['wall.regen']==pytest.approx(1430.1*2.5)
    rng=np.random.default_rng(417);n=500
    changes={level(ws('Attack','Damage')):rng.integers(0,6001,n),level(ws('Defense','Health')):rng.integers(0,6001,n),
             level(ws('Defense','Health Regen')):rng.integers(0,6001,n),level(ws('Defense','Wall Health')):rng.integers(0,1801,n),
             level(ws('Defense','Defense Absolute')):rng.integers(0,5001,n),
             level(ws('Utility','Enemy Attack Level Skip')):rng.integers(0,700,n)}
    b=s.batch(changes)
    for i in range(n):
        delta={k:v[i] for k,v in changes.items()}
        f=s.calculate_full(delta);assert s.calculate(delta)==f
        for k,v in f.items():assert b[k][i]==pytest.approx(v)


def test_duplicate_completion_is_rejected(tmp_path):
    # Reject a poisoned/duplicate first row without altering real source files.
    source=BASE.parent/'range-completion'
    for p in source.glob('rend-range-*-v1.8.4.json'):
        (tmp_path/p.name).symlink_to(p)
    a=tmp_path/'rend-range-attack-v1.8.4.json'
    j=json.loads(a.read_text());j['entries'][0]['rows'][0][0]=1
    a.unlink();a.write_text(json.dumps(j))
    with pytest.raises(ValueError,match='overlapping'):load_complete_rend_catalog(BASE,tmp_path)
