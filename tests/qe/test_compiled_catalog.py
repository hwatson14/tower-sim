"""Catalog/level engine tests: data anchors from Rend 1.8.4, not game certification."""
from pathlib import Path
from types import SimpleNamespace
import os
import numpy as np
import pytest
from qe.compiled_catalog import Catalog, Track, TrackId
from qe.compiled_account import AccountLevels, from_ids_state, from_rend_batches
from qe.compiled_level_model import build_level_model, compile_account, level, lab, uw

ROOT=Path(__file__).resolve().parents[2]
STAMP='2026-12-06T22:20:22.305Z'
CL=uw('Chain Lightning','Damage')
CHANCE=uw('Chain Lightning','Chance %')
QTY=uw('Chain Lightning','Quantity')
REGEN=lab('Wall Regen')


@pytest.fixture(scope='module')
def catalog():
    # The optional explicit source path supports testing a projected snapshot
    # without a whole checkout. Normal repository runs use the full captured tables.
    if os.getenv('TOWERSIM_TEST_CATALOG_DIR'):
        d=Path(os.environ['TOWERSIM_TEST_CATALOG_DIR'])
        return Catalog.load(d/'index.json',d/'ladders.json')
    d=ROOT/'kb/global-rules/tables'
    return Catalog.load(d/'rend-catalog-index-v1.8.4.json',d/'rend-mechanic-slice-v1.8.4.json')


@pytest.fixture(scope='module')
def engine(catalog):
    return build_level_model(catalog)


def snapshot(catalog, levels):
    return AccountLevels('fixture',STAMP,catalog.version,catalog.game_version,levels)


def test_independent_rend_price_anchors(catalog):
    # Separate Rend upgrade_cost call for these exact ranges; these are list prices.
    assert catalog.tracks[CL].effect(19)==898
    assert catalog.tracks[CL].effect(20)==1094
    assert catalog.tracks[CL].list_cost(19,21)==796
    assert catalog.tracks[CHANCE].list_cost(9,10)==170
    assert catalog.tracks[REGEN].list_cost(25,26)==187830000000
    assert catalog.tracks[REGEN].research_seconds_1x(25,26)==14268000
    with pytest.raises(ValueError):
        catalog.tracks[REGEN].effect(0)  # raw source does not supply level zero
    with pytest.raises(ValueError):
        catalog.tracks[CL].list_cost(21,19)


def test_sparse_levels_and_integer_cost_before_float_conversion():
    k=TrackId('lab','fixture')
    track=Track(k,{'maxLevel':4,'currency':'coins','levels':[
        {'level':1,'cost':'1000000000000000000000000000000000000','effectValue':1},
        {'level':2,'cost':'7','effectValue':2},
        {'level':4,'cost':'11','effectValue':4}]},'fixture')
    assert track.list_cost(1,2)==7
    assert track.list_cost(3,4)==11
    with pytest.raises(ValueError): track.list_cost(2,4)
    with pytest.raises(ValueError): track.effect(3)
    inputs,rules={},{}
    track.bind(inputs,rules)
    from qe.compiled_engine import Engine
    p=k.prefix
    s=Engine(inputs,rules).compile({p+'/from_level':1,p+'/level':2},[p+'/list_cost',p+'/base_effect'])
    assert s.calculate()[p+'/list_cost']==7
    np.testing.assert_array_equal(s.batch({p+'/from_level':[1,3],p+'/level':[2,4]})[p+'/list_cost'],[7,11])
    with pytest.raises(ValueError): s.batch({p+'/level':[2,3]})


def test_mixed_catalog_versions_rejected():
    meta={'schema_version':1,'catalog':'rend','catalog_version':'1','game_version':1}
    with pytest.raises(ValueError): Catalog(dict(meta,domains={}),dict(meta,game_version=2,entries=[]))


def test_rend_import_preserves_level_not_activation(catalog):
    row={'available':True,'domain':'ultimateWeapon','key':'Chain Lightning','catalogVersion':catalog.version,
         'gameVersion':catalog.game_version,'account':{'tracks':[{'track':'Damage','levelInSave':19}, {'track':'Smite','levelInSave':0}]}}
    batch={'profile':{'id':'fixture'},'results':[row]}
    s=from_rend_batches(catalog,[batch],before_data_at=STAMP,after_data_at=STAMP,profile_id='fixture')
    assert s.levels[CL]==19
    assert s.levels[uw('Chain Lightning','Smite')]==0
    assert 'cl.smite.active' not in s.state()
    with pytest.raises(ValueError): from_rend_batches(catalog,[batch],before_data_at=STAMP,after_data_at='2026-12-07T00:00:00Z',profile_id='fixture')
    with pytest.raises(ValueError): from_rend_batches(catalog,[batch],before_data_at=STAMP,after_data_at=STAMP,profile_id='other')
    with pytest.raises(ValueError): s.state([QTY])


def test_ids_state_adapter(catalog):
    account=SimpleNamespace(labs={'Wall Regen':25,'absent':None},uw_tracks={'Chain Lightning':[SimpleNamespace(track_name='Chance',level=9)],'Golden Tower':[SimpleNamespace(track_name='Multiplier',level=13)]})
    s=from_ids_state(catalog,account,captured_at=STAMP)
    assert s.levels=={REGEN:25,CHANCE:9,uw('Golden Tower','Bonus'):13}


def cl_session(catalog,engine):
    return compile_account(engine,snapshot(catalog,{CL:19,CHANCE:9,QTY:3}),[CL.prefix+'/list_cost','cl.damage_per_hit','cl.expected_dps'],modifiers={
        'tower.damage':100,'cl.enabled':1,'cl.eligible_hits_per_s':2,
        'cl.multiplier.resolved_additive':0,'cl.multiplier.resolved_factor':1,
        'cl.quantity.resolved_additive':0,'cl.chance_pct.resolved_additive':0})


def test_level_to_effect_and_cost_to_dependent_stat(catalog,engine):
    s=cl_session(catalog,engine)
    baseline=s.calculate(); assert baseline['cl.damage_per_hit']==89800
    assert baseline['cl.expected_dps']==pytest.approx(89800*4*.185*2)
    upgraded=s.calculate({level(CL):20})
    assert upgraded[CL.prefix+'/list_cost']==362
    assert upgraded['cl.damage_per_hit']==109400
    assert upgraded['cl.expected_dps']/baseline['cl.expected_dps']==pytest.approx(1094/898)
    assert s.calculate({level(CL):21,level(CHANCE):10,level(QTY):4})['cl.expected_dps']==pytest.approx(132800*5*.2*2)
    assert s.calculate()==baseline
    with pytest.raises(ValueError): s.calculate({level(CL):32})
    with pytest.raises(ValueError): s.calculate({level(CL):18})  # cost is not a refund
    with pytest.raises(ValueError): compile_account(engine,snapshot(catalog,{CL:19}),['cl.damage_per_hit'],modifiers={})


def test_batch_matches_uncached_500_distinct_level_states(catalog,engine):
    s=cl_session(catalog,engine)
    rng=np.random.default_rng(417)
    changes={level(CL):rng.integers(19,22,500),level(CHANCE):rng.integers(9,12,500),level(QTY):rng.integers(3,5,500),'tower.damage':rng.uniform(1,1e9,500)}
    batch=s.batch(changes)
    for i in range(500):
        delta={k:v[i] for k,v in changes.items()}
        full=s.calculate_full(delta)
        assert s.calculate(delta)==full
        for k,v in full.items(): assert batch[k][i]==pytest.approx(v)


def test_wall_and_cf_from_lab_levels(catalog,engine):
    levels={REGEN:25,lab('Wall Fortification'):49,lab('Wall Thorns'):17,lab('Chrono Field Damage Reduction'):1,lab('Chrono Field Reduction %'):30,lab('Chrono Field Duration'):30,uw('Chrono Field','Duration'):15,uw('Chrono Field','Cooldown'):12}
    s=compile_account(engine,snapshot(catalog,levels),['wall.regen','wall.hp_final','wall.thorns_pct','cf.duration','cf.mean_dr_fraction',REGEN.prefix+'/list_cost',REGEN.prefix+'/research_seconds_1x'],modifiers={'tower.regen':100,'wall.regen_pct.resolved_additive':0,'tower.hp':1000,'wall.ratio_pct':100,'wall.multiplier':1,'tower.thorns_pct':99,'cf.duration.resolved_additive':0,'cf.period.resolved_additive':0,'cf.enabled':1})
    r=s.calculate()
    assert r['wall.regen']==250
    assert r['wall.hp_final']==pytest.approx(10800)
    assert r['wall.thorns_pct']==pytest.approx(16.83)
    assert r['cf.duration']==50
    assert r['cf.mean_dr_fraction']==pytest.approx(.25*50/60)
    r=s.calculate({level(REGEN):26,'cf.enabled':0})
    assert r['wall.regen']==260 and r[REGEN.prefix+'/list_cost']==187830000000
    assert r[REGEN.prefix+'/research_seconds_1x']==14268000
    assert r['cf.mean_dr_fraction']==0
    assert s.calculate({level(lab('Chrono Field Damage Reduction')):0})['cf.mean_dr_fraction']==0


def test_target_specific_shock_thunder_smite(catalog,engine):
    s=compile_account(engine,snapshot(catalog,{lab('Shock Chance'):18,lab('Shock Multiplier'):14,lab('Chain Lightning Shock'):1,lab('Chain Thunder'):12,uw('Chain Lightning','Smite'):0}),['cl.shock.application_pct','cl.shock.target_multiplier','cl.thunder.reduction_pct','cl.smite.capped_raw_damage'],modifiers={'cl.enabled':1,'cl.dc.enabled':1,'cl.dc.stack_cap':20,'cl.shock.stacks':4,'cl.thunder.qualified_health_loss_pct':24,'cl.smite.active':0,'cl.smite.successes':150,'enemy.wave_hp':1000})
    r=s.calculate()
    assert r['cl.shock.application_pct']==23
    assert r['cl.shock.target_multiplier']==pytest.approx(6.28)
    assert r['cl.thunder.reduction_pct']==36
    assert r['cl.smite.capped_raw_damage']==0  # unlocked state not inferred from level zero
    assert s.calculate({'cl.dc.enabled':0})['cl.shock.target_multiplier']==pytest.approx(1.66)
    assert s.calculate({'cl.thunder.qualified_health_loss_pct':17.999})['cl.thunder.reduction_pct']==20
    assert s.calculate({'cl.thunder.qualified_health_loss_pct':18})['cl.thunder.reduction_pct']==30
    assert s.calculate({'cl.smite.active':1})['cl.smite.capped_raw_damage']==50
    b=s.batch({'cl.dc.enabled':[0,1],'cl.shock.stacks':[3,30],'cl.thunder.qualified_health_loss_pct':[0,100]})
    np.testing.assert_allclose(b['cl.shock.target_multiplier'],[1.66,27.4])
    np.testing.assert_array_equal(b['cl.thunder.reduction_pct'],[0,36])


def test_coverage_is_dependency_derived(catalog,engine):
    rows=catalog.coverage(engine)
    assert len(rows)==len(catalog.inventory)
    cl=next(r for r in rows if r['entity']=='Chain Lightning' and r['track']=='Damage')
    assert cl['status']=='runtime_linked'
    assert 'cl.expected_dps' in cl['runtime_outputs']
    assert cl['mechanics_verified'] is False
    slow=next(r for r in rows if r['entity']=='Chrono Field' and r['track']=='Slow %')
    assert slow['status']=='runtime_linked'
    assert 'cf.slow_pct' in slow['runtime_outputs']
