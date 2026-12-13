"""Perk composition and timing tests: source anchors and independent trace oracle."""
from pathlib import Path
import numpy as np
import pytest
from qe.compiled_catalog import Catalog
from qe.compiled_modules import ModuleTables
from qe.compiled_run_mechanics import perk
from qe.compiled_timing import (Clock,PackageEvent,trace_clocks,overlap_seconds,time_weighted_multiplier,
    sample_packages,periodic_active_seconds,trace_from_values,trace_shared_cooldowns,build_timing_model,TIMING_OUTPUTS,
    compare_timing_observations)
from qe.compiled_level_model import level,lab,uw
from qe.compiled_composition import slot,ws

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def model():
    d=ROOT/'kb/global-rules/tables';index=d/'rend-catalog-index-v1.8.4.json'
    c=Catalog.load_many(index,sorted(p for p in d.glob('rend-*-v1.8.4.json') if p!=index))
    t=ModuleTables.load(ROOT/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    return build_timing_model(c,t),t


def session(model,outputs,changes):
    engine,_=model
    required=set(engine._order(outputs))&engine.inputs.keys()
    # Explicit synthetic neutral fixture. Never a production default policy.
    state={k:1. if engine.inputs[k].unit=='x' and not any(token in k for token in ('_additive','_substat','.roll.')) else 0. for k in required}
    state.update({k:v for k,v in changes.items() if k in required})
    return engine.compile(state,outputs)


def picks(*pairs):
    return {level(perk(k)):n for k,n in pairs}


def run_perks():
    return {'run.perks_allowed':1,level(lab('Unlock Perks')):1,level(lab('Standard Perks Bonus')):25,level(lab('Improve Trade-off Perks')):10}


def test_standard_and_tradeoff_anchors(model):
    outputs=['perk.total.health_factor','perk.total.damage_factor','perk.total.regen_factor','perk.total.coins_factor',
             'perk.total.boss_specific_health_factor','perk.standard.wave_requirement_fraction','perk.standard.defense_pp',
             'perk.standard.free_upgrade_pp','perk.standard.orbs','perk.standard.bounce_targets','perk.standard.game_speed_add']
    state=run_perks()|picks((0,5),(1,5),(2,5),(3,5),(4,3),(7,2),(8,5),(9,5),(10,3),(12,1),
                           (40,1),(41,1),(42,1),(43,1),(47,1),(48,1))
    s=session(model,outputs,state)
    r=s.calculate()
    assert list(r.values())==pytest.approx([2.5*.3*.4,2.1875*1.65*.5,5.9375*8.8*.1,2.1875*1.98,8*.265,.25,25,31.25,2,6,1.25])
    assert s.calculate({'run.perks_allowed':0})==dict(zip(outputs,[1,1,1,1,1,1,0,0,0,0,0]))
    with pytest.raises(ValueError):s.calculate({level(perk(0)):6})
    with pytest.raises(ValueError):s.calculate({level(lab('Unlock Perks')):0})


def test_every_perk_pick_gate_and_uw_fixed_values(model):
    engine,_=model
    keys=[*range(15),*range(20,29),*range(40,50)]
    outputs=[f'perk.{k}.picks' for k in keys]+['perk.uw.cf_duration_add','perk.uw.bh_duration_add','perk.uw.cl_damage_factor','perk.uw.ilm_catalog_mine_value','perk.uw.ilm_extra_sets']
    st=run_perks()|picks(*[(k,1) for k in keys])
    st.update({'run.uw.'+n+'.available':1 for n in ('sm','ps','dw','ilm','gt','cl','cf','bh','sl')})
    s=session(model,outputs,st)
    assert list(s.calculate().values())==[1]*34+[5,12,2,6,1]
    assert s.calculate({level(lab('Standard Perks Bonus')):0})['perk.uw.bh_duration_add']==12
    with pytest.raises(ValueError):s.calculate({'run.uw.bh.available':0})
    assert s.calculate({'run.uw.bh.available':0,'run.perks_allowed':0})['perk.uw.bh_duration_add']==0


def test_perks_propagate_without_double_counting(model):
    st=run_perks()|picks((0,5),(1,5),(2,5),(9,5),(25,1))
    st.update({'run.uw.cl.available':1,level(ws('Defense','Health')):1,level(ws('Defense','Health Regen')):1,
               level(ws('Attack','Damage')):1,level(ws('Defense','Defense Percent')):99,level(lab('Defense %')):50,
               level(ws('Defense','Wall Health')):1,level(lab('Wall Regen')):25,
               level(uw('Chain Lightning','Damage')):19,'cl.enabled':1})
    s=session(model,['tower.hp','tower.regen','tower.damage','wall.hp_pre_fort','wall.regen','tower.defense_raw_pct','tower.defense_pct','cl.damage_per_hit'],st)
    a=s.calculate({'run.perks_allowed':0});b=s.calculate()
    assert b['tower.hp']==pytest.approx(a['tower.hp']*2.5)
    assert b['tower.regen']==pytest.approx(a['tower.regen']*5.9375)
    assert b['wall.hp_pre_fort']==pytest.approx(a['wall.hp_pre_fort']*2.5)
    assert b['wall.regen']==pytest.approx(a['wall.regen']*5.9375)
    assert b['tower.damage']==pytest.approx(a['tower.damage']*2.1875)
    assert b['cl.damage_per_hit']==pytest.approx(a['cl.damage_per_hit']*2.1875*2)
    assert b['tower.defense_raw_pct']==pytest.approx(a['tower.defense_raw_pct']+25)
    assert b['tower.defense_pct']==min(98,b['tower.defense_raw_pct'])


def test_gt_research_perk_and_module_order(model):
    _,t=model
    st=run_perks()|picks((24,1),(26,1),(27,1))
    st.update({'run.uw.gt.available':1,'run.uw.cf.available':1,'run.uw.bh.available':1,
        'module.core.primary.module_id':t.module_id('Core','Multiverse Nexus'),'module.core.primary.rarity_id':t.rarity_id('Ancestral'),
        level(slot('Core','primary')):201,'module.core.primary.roll.1.id':t.roll_id('Core','Golden Tower - Bonus'),
        'module.core.primary.roll.1.value':4,'module.core.primary.roll.2.id':t.roll_id('Core','Golden Tower - Duration'),
        'module.core.primary.roll.2.value':7,level(uw('Golden Tower','Bonus')):13,level(lab('Golden Tower Bonus')):25,
        level(uw('Golden Tower','Duration')):7,level(lab('Golden Tower Duration')):20,
        level(uw('Black Hole','Duration')):17,level(lab('Blackhole Coin Bonus')):20,
        level(uw('Chrono Field','Duration')):15,level(lab('Chrono Field Duration')):30})
    s=session(model,['gt.multiplier','gt.duration','bh.duration','bh.multiplier','cf.duration'],st)
    assert s.calculate()==pytest.approx({'gt.multiplier':(15.4+3.75)*1.5+4,'gt.duration':49,'bh.duration':44,'bh.multiplier':11,'cf.duration':55})
    assert s.calculate({'gt.multiplier.other_additive':1})['gt.multiplier']==pytest.approx((15.4+3.75+1)*1.5+4)
    r=s.calculate({'run.perks_allowed':0})
    assert r==pytest.approx({'gt.multiplier':15.4+3.75+4,'gt.duration':49,'bh.duration':32,'bh.multiplier':11,'cf.duration':50})


def test_perk_batch_parity(model):
    st=run_perks()|picks((0,1),(1,1),(2,1))
    st[level(ws('Defense','Health'))]=1
    s=session(model,['tower.hp','perk.total.damage_factor','perk.total.regen_factor','perk.total.coins_factor','perk.standard.defense_pp','perk.standard.wave_requirement_fraction'],st)
    n=1000;rng=np.random.default_rng(417)
    changes={level(perk(0)):rng.integers(0,6,n),level(perk(1)):rng.integers(0,6,n),level(perk(2)):rng.integers(0,6,n),
             level(perk(41)):rng.integers(0,2,n),level(lab('Standard Perks Bonus')):rng.integers(0,26,n),
             'tower.hp.runtime_factor':np.linspace(1,2,n)}
    b=s.batch(changes)
    for i in range(n):
        delta={k:v[i] for k,v in changes.items()};f=s.calculate_full(delta)
        assert s.calculate(delta)==f
        for k,v in f.items():assert b[k][i]==pytest.approx(v)


def test_periodic_windows_boundary_and_overlap():
    clocks=[Clock('a',10,4,0,False),Clock('b',10,3,2,False)]
    tr=trace_clocks(clocks,100,(),0)
    assert tr['a'].cast_count==10 and tr['a'].active_seconds==40
    assert tr['b'].active_seconds==30
    assert overlap_seconds(tr['a'],tr['b'])==20
    assert time_weighted_multiplier(tr,{'a':2,'b':3})==pytest.approx(2.4)
    c=Clock('c',10,4,10,False)
    assert trace_clocks([c],33,(),0)['c'].active_seconds==11
    assert trace_clocks([c],10,(),0)['c'].cast_count==0
    assert periodic_active_seconds(10,4,10,33)==11
    with pytest.raises(ValueError):trace_clocks([c,c],33,(),0)


def test_packages_carry_exclusions_and_extension():
    events=tuple(PackageEvent(t) for t in range(30,180,30))+(PackageEvent(1,'ally'),PackageEvent(180))
    tr=trace_clocks([Clock('gt',60,20,60,True),Clock('bh',40,15,40,True),Clock('bot',50,20,50,False)],180,events,10)
    np.testing.assert_array_equal(tr['gt'].casts,[50,90,140])
    np.testing.assert_array_equal(tr['bh'].casts,[30,60,90,120,150])
    np.testing.assert_array_equal(tr['bot'].casts,[50,100,150])
    assert tr['gt'].active_seconds==60 and tr['bh'].active_seconds==75
    a=Clock('union',10,6,0,True);b=Clock('extend',10,6,0,True,'extend')
    r=trace_clocks([a,b],13,[PackageEvent(4)],6)
    np.testing.assert_array_equal(r['union'].casts,[0,4])
    assert r['union'].active_seconds==10 and r['extend'].active_seconds==12
    # A jump across several thresholds counts each modeled cast, not one window.
    r=trace_clocks([Clock('instant',10,0,10,True)],10,[PackageEvent(1)],30)['instant']
    assert r.cast_count==3 and r.active_seconds==0
    np.testing.assert_array_equal(r.casts,[1,1,1])
    assert not r.casts.flags.writeable


def test_pulse_union_and_seeded_opportunities():
    clock=Clock('pulse',10,2,0,False,pulse_offsets=(0,1,5))
    r=trace_clocks([clock],10,(),0)['pulse']
    assert r.cast_count==1 and r.active_seconds==5
    np.testing.assert_array_equal(r.windows,[[0,3],[5,7]])
    assert sample_packages([10,20,30],0,[False,True,False],seed=1)==(PackageEvent(20),)
    a=sample_packages(np.arange(1,100),.4,np.zeros(99,dtype=bool),seed=23)
    assert a==sample_packages(np.arange(1,100),.4,np.zeros(99,dtype=bool),seed=23)
    with pytest.raises(ValueError):sample_packages([10],1.1,[False],seed=1)
    with pytest.raises(ValueError):sample_packages([10],[.5],[False],seed=1)
    with pytest.raises(ValueError):Clock('bad',0,1,0,False)


def test_500_random_integer_traces_against_independent_tick_oracle():
    rng=np.random.default_rng(20261207)
    for _ in range(500):
        h=int(rng.integers(10,200));p=int(rng.integers(1,30));d=int(rng.integers(0,40))
        first=int(rng.integers(0,40));reduction=int(rng.integers(0,20))
        events=[PackageEvent(int(t),'regular' if j%3 else 'ally') for j,t in enumerate(rng.integers(0,h+1,20))]
        counts=np.bincount([int(e.time) for e in events if e.kind=='regular'],minlength=h+1)
        due=first;credit=0;casts=[];covered=np.zeros(h,dtype=bool)
        for tick in range(h):
            credit+=counts[tick]*reduction
            while tick+credit>=due:
                casts.append(tick);covered[tick:min(h,tick+d)]=True;due+=p
        r=trace_clocks([Clock('x',p,d,first,True)],h,events,reduction)['x']
        np.testing.assert_array_equal(r.casts,casts)
        assert r.active_seconds==np.count_nonzero(covered)
        baseline=trace_clocks([Clock('x',p,d,first,False)],h,events,reduction)['x']
        assert baseline.active_seconds==periodic_active_seconds(p,d,first,h)


def test_vectorized_periodic_formula_matches_trace():
    rng=np.random.default_rng(3);p=rng.uniform(1,100,200);d=rng.uniform(0,120,200);f=rng.uniform(0,30,200)
    a=periodic_active_seconds(p,d,f,123.)
    for i in range(len(p)):
        r=trace_clocks([Clock('x',p[i],d[i],f[i],False)],123,(),0)['x']
        assert a[i]==pytest.approx(r.active_seconds)


def test_mvn_and_perk_clock_integration(model):
    _,t=model
    st=run_perks()|picks((27,1))
    st.update({'run.uw.bh.available':1,'gt.enabled':1,'bh.enabled':1,'dw.enabled':1,
        'module.core.primary.module_id':t.module_id('Core','Multiverse Nexus'),'module.core.primary.rarity_id':t.rarity_id('Ancestral'),
        level(slot('Core','primary')):201,level(uw('Golden Tower','Cooldown')):18,level(uw('Black Hole','Cooldown')):15,
        level(uw('Death Wave','Cooldown')):20,level(uw('Golden Tower','Duration')):7,
        level(uw('Black Hole','Duration')):17,'timing.horizon':200,'timing.gt.first_due':80,'timing.bh.first_due':80})
    outputs=[*TIMING_OUTPUTS,'timing.gt.no_package_active_seconds','timing.bh.no_package_active_seconds']
    s=session(model,outputs,st);v=s.calculate()
    # (120+50+100)/3-10=80s.
    assert v['mvn.period']==80
    assert v['bh.duration']==44
    r=trace_from_values(v,{'gt':80,'bh':80},200,())
    np.testing.assert_array_equal(r['gt'].casts,[80,160])
    np.testing.assert_array_equal(r['bh'].casts,r['gt'].casts)
    assert r['gt'].active_seconds==v['timing.gt.no_package_active_seconds']==44
    assert r['bh'].active_seconds==v['timing.bh.no_package_active_seconds']==84
    with pytest.raises(ValueError):trace_from_values(v,{'gt':80,'bh':81},200,())
    assert s.calculate({'run.perks_allowed':0})['bh.duration']==32


def test_shared_cooldowns_include_death_wave_casts_and_check_mvn_phase():
    values = {'gt.enabled': 1, 'bh.enabled': 1, 'cf.enabled': 1, 'dw.enabled': 1,
              'gt.duration': 49, 'bh.duration': 33.4, 'cf.duration': 53.5,
              'gt.period': 103.8, 'bh.period': 50, 'cf.period': 60, 'dw.period': 87,
              'mvn.period': 70, 'gcomp.reduction': 0}
    phases = {'gt': 70, 'bh': 70, 'dw': 70, 'cf': 60}
    traces = trace_shared_cooldowns(values, phases, 600, ())
    expected = list(range(70, 600, 70))
    for name in ('gt', 'bh', 'dw'):
        np.testing.assert_array_equal(traces[name].casts, expected)
    assert traces['dw'].active_seconds == 0
    assert overlap_seconds(traces['gt'], traces['bh']) == pytest.approx(267.2)
    np.testing.assert_array_equal(traces['cf'].casts, list(range(60, 600, 60)))
    with pytest.raises(ValueError, match='shared first due'):
        trace_shared_cooldowns(values, phases | {'dw': 71}, 600, ())
    separate = trace_shared_cooldowns(values | {'mvn.period': 0}, phases | {'dw': 87}, 180, ())
    np.testing.assert_array_equal(separate['dw'].casts, [87, 174])
    assert 'dw' not in trace_shared_cooldowns(values | {'dw.enabled': 0}, phases, 600, ())


def test_perk_bracket_intervals_and_no_retroactive_first_offer(model):
    st=run_perks()|{level(lab('Waves Required')):13}
    s=session(model,['perk.selected_count','perk.interval_base_waves','perk.current_bracket_interval_waves'],st)
    assert list(s.calculate().values())==[0,200,187]
    assert list(s.calculate(picks((10,3))).values())==[3,200,46]
    twenty=picks((10,3),(0,5),(1,5),(2,5),(3,2))
    assert list(s.calculate(twenty).values())==[20,250,59]
    thirty=twenty|picks((3,5),(8,5),(7,2))
    assert list(s.calculate(thirty).values())==[30,300,71]
    forty=thirty|picks((5,5),(6,5))
    assert list(s.calculate(forty).values())==[40,350,84]
    assert s.calculate({'run.perks_allowed':0})['perk.current_bracket_interval_waves']==0
    # Published 8% SPB / 3 PWR / 3 Waves Required example.
    assert s.calculate(picks((10,3))|{level(lab('Waves Required')):3,level(lab('Standard Perks Bonus')):8})['perk.current_bracket_interval_waves']==69


def test_explicit_package_reference_scenario():
    # Same nominal clocks/package opportunities as a separately queried Rend
    # sampled trace. Here first due = period, and we use continuous carry time.
    # Do not force parity to Rend's one-second tick/window-start convention.
    clocks=[Clock('GT',60,20,60,True,'extend'),Clock('BH',40,15,40,True),Clock('GB',50,20,50,False)]
    events=[PackageEvent(t) for t in range(30,600,30)]
    traces=trace_clocks(clocks,600,events,10)
    assert [traces[k].active_seconds for k in ('GT','BH','GB')]==[250,285,220]
    assert [overlap_seconds(traces[a],traces[b]) for a,b in [('GT','BH'),('GT','GB'),('BH','GB')]]==[150,110,105]

def test_observed_timing_needs_synchronized_casts_and_active_windows():
    traces = trace_clocks(
        [Clock('gt', 10, 4, 10, True), Clock('bh', 12, 5, 12, True)],
        40, [PackageEvent(8)], 3,
    )
    captures = {
        'gt': {'casts': [8, 17, 27, 37], 'active_windows': [[8, 12], [17, 21], [27, 31], [37, 40]]},
        'bh': {'casts': [9, 21, 33], 'active_windows': [[9, 14], [21, 26], [33, 38]]},
    }
    tolerance = {'timestamp_tolerance': 0.2, 'overlap_tolerance': 0.2}
    report = compare_timing_observations(traces, captures, **tolerance)
    assert report['status'] == 'match'
    assert report['gt_bh_overlap']['observed_seconds'] == 4

    shifted = captures | {'bh': {'casts': [10, 21, 33], 'active_windows': [[10, 15], [21, 26], [33, 38]]}}
    report = compare_timing_observations(traces, shifted, **tolerance)
    assert report['status'] == 'mismatch'
    assert report['weapons']['bh']['casts']['max_absolute_error_seconds'] == 1
    assert report['gt_bh_overlap']['absolute_error_seconds'] == 1
    with pytest.raises(ValueError, match='explicitly cover'):
        compare_timing_observations(traces, {'gt': captures['gt']}, **tolerance)
