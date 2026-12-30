"""Source anchors and independent arithmetic oracles for wave/combat mechanics."""
from pathlib import Path
from decimal import Decimal
import numpy as np
import pytest
from qe.compiled_catalog import Catalog
from qe.compiled_modules import ModuleTables
from qe.compiled_composition import ws, enhancement, vault, card, slot
from qe.compiled_level_model import level,lab
from qe.compiled_wave import (EnemyCurves, WaveState, skip_transition, progress_schedule,
    free_upgrade_rolls, skipped_wave_reward_factors, SKIP_SCALE, TYPES)
from qe.compiled_combat import (build_combat_model, incoming_damage, heal_capped,
    thorns_damage, Contact, contact_trace)
from qe.compiled_run_mechanics import perk

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def setup():
    d=ROOT/'kb/global-rules/tables';i=d/'rend-catalog-index-v1.8.4.json'
    c=Catalog.load_many(i,sorted(p for p in d.glob('rend-*-v1.8.4.json') if p!=i))
    t=ModuleTables.load(ROOT/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    curves=EnemyCurves.load(ROOT/'kb/enemies/tables')
    return build_combat_model(c,t,curves),c,t,curves


def session(setup,outputs,changes):
    e,*_=setup
    required=set(e._order(outputs))&e.inputs.keys()
    # Neutral synthetic fixtures only; production must supply its own inputs.
    state={k:1. if e.inputs[k].unit=='wave' or (e.inputs[k].unit=='x' and not any(w in k for w in ('additive','substat','.roll.'))) else 0. for k in required}
    state.update({k:v for k,v in changes.items() if k in required})
    return e.compile(state,outputs)


def test_retained_enemy_curves_boundaries(setup):
    _,_,_,t=setup
    assert len(t.columns)==27 and len(t.waves)==76
    tier=t.column_id('Tier 1')
    assert t.lookup('health',tier,1,0)==2.35
    assert t.lookup('attack',tier,10,0)==4.81
    assert t.lookup('health',tier,5,1)==pytest.approx(2.35+(18.36-2.35)*4/9)
    with pytest.raises(ValueError):t.lookup('health',tier,5,0)
    with pytest.raises(ValueError):t.lookup('attack',tier,100001,1)
    with pytest.raises(ValueError):t.lookup('health',t.column_id('Legend'),45000,0)
    with pytest.raises(ValueError):t.lookup('health',t.column_id('Legend'),44000,1)
    assert np.isfinite(t.lookup('health',t.column_id('Legend'),40000,0))
    with pytest.raises(ValueError):t.column_id('Tier 22')
    with pytest.raises(ValueError):t.column_id('Mythic')
    np.testing.assert_allclose(t.lookup('attack',[tier,t.column_id('Tier 2')],[1,10],0),[1.18,96.19])


def test_deterministic_els_and_changed_rates():
    start=WaveState(1,1,1)
    assert start.advance(1000,50,25)==WaveState(1001,501,751)
    assert start.advance(100,0,100)==WaveState(101,101,1)
    assert start.advance(3,25,33)==WaveState(4,4,4,75_000_000,99_000_000)
    a=progress_schedule(start,[(3,25,33),(1,50,5),(96,50,50)])
    assert a[2]==WaveState(5,4,4,25_000_000,4_000_000)
    assert a[-1]==WaveState(101,52,52,25_000_000,4_000_000)
    with pytest.raises(ValueError):start.advance(-1,10,10)
    with pytest.raises(ValueError):WaveState(1,2,1)
    with pytest.raises(ValueError):skip_transition(1,101,0)


def test_skip_transition_1000_independent_decimal_oracles():
    rng=np.random.default_rng(417)
    for _ in range(1000):
        n=int(rng.integers(0,500));rate=int(rng.integers(0,100_000_001))
        carry=int(rng.integers(0,SKIP_SCALE))
        p=Decimal(rate)/Decimal(SKIP_SCALE);c=Decimal(carry)/Decimal(SKIP_SCALE);adv=0
        for _ in range(n):
            c+=p
            if c>=1:c-=1
            else:adv+=1
        observed=skip_transition(n,float(p*100),carry)
        assert observed==(adv,int(c*SKIP_SCALE))
        n1=n//2
        a,c1=skip_transition(n1,float(p*100),carry)
        b,c2=skip_transition(n-n1,float(p*100),c1)
        assert observed==(a+b,c2)


def test_els_composed_order_and_unobserved_levels(setup):
    st={'els.enabled':1,level(ws('Utility','Enemy Attack Level Skip')):400,
        level(lab('Enemy Attack Level Skip')):20,level(vault('power.utility.enemyAttackSkip')):1,
        level(enhancement('Enemy Level Skips +')):32,'els.attack.relic_pp':2,
        'battle.els_subtract_raw_pp':5,'battle.els_multiply_reduction_raw_pp':55,
        'battle.els_decay_raw_pp':3,level(lab('Battle Condition Reduction')):10,level(lab('Enemy Level Skip Reduction')):9}
    s=session(setup,['els.attack.workshop_pp','els.attack.raw_pct','els.attack.effective_pct','battle.els_multiply_factor'],st)
    raw=(20.05+2+.5+2)*1.32
    assert s.calculate()==pytest.approx(dict(zip(s.outputs,[20.05,raw,(raw-5*.71)*.6095-2.4,.6095])))
    assert s.calculate({level(ws('Utility','Enemy Attack Level Skip')):401})['els.attack.workshop_pp']==pytest.approx(20.1)
    assert s.calculate({'els.enabled':0})['els.attack.effective_pct']==0


def test_wave_to_enemy_stats_type_lab_perk_separation(setup):
    _,_,_,c=setup
    st={'enemy.column_id':c.column_id('Tier 1'),'enemy.type_id':TYPES.index('Boss'),
        level(lab('Boss Health')):30,level(lab('Common Enemy Health')):30}
    s=session(setup,['wave.attack','wave.health','enemy.base_health','enemy.max_health','enemy.nominal_attack'],st)
    r=s.calculate()
    assert r==pytest.approx({'wave.attack':1,'wave.health':1,'enemy.base_health':2.35,'enemy.max_health':2.35*20*.91,'enemy.nominal_attack':1.18})
    assert s.calculate({level(lab('Common Enemy Health')):0})['enemy.max_health']==r['enemy.max_health']
    b=s.calculate({'enemy.type_id':TYPES.index('Basic')})
    assert b['enemy.max_health']==pytest.approx(2.35*.88)
    assert s.calculate({'enemy.type_id':TYPES.index('Overcharge')})['enemy.max_health']==pytest.approx(2.35*20)
    # Two separate progression counters: next 100 display waves at 25/50%.
    st.update({'els.enabled':1,level(ws('Utility','Enemy Attack Level Skip')):499,
               level(ws('Utility','Enemy Health Level Skip')):699,
               'els.health.other_additive_pp':15,'wave.target_display':101,'enemy.interpolate':1})
    t=session(setup,['wave.attack','wave.health'],st)
    assert t.calculate()=={'wave.attack':24+52,'wave.health':51}


def test_wave_batch_and_full_parity(setup):
    st={'els.enabled':1,'wave.target_display':1001,level(ws('Utility','Enemy Attack Level Skip')):499,
        level(ws('Utility','Enemy Health Level Skip')):499,'enemy.interpolate':1}
    s=session(setup,['wave.attack','wave.health','wave.attack_carry_ticks','wave.health_carry_ticks','enemy.base_health','enemy.base_attack'],st)
    rng=np.random.default_rng(22);n=500
    changes={'wave.target_display':rng.integers(1,5001,n),level(ws('Utility','Enemy Attack Level Skip')):rng.integers(0,700,n),
             level(ws('Utility','Enemy Health Level Skip')):rng.integers(0,700,n),'enemy.column_id':rng.integers(0,21,n)}
    b=s.batch(changes)
    for i in range(n):
        delta={k:v[i] for k,v in changes.items()};f=s.calculate_full(delta)
        assert s.calculate(delta)==f
        for k,v in f.items():assert b[k][i]==pytest.approx(v)


def test_free_upgrade_rolls_include_overcap_and_skipped_waves():
    a=free_upgrade_rolls([100,250,0],100_000,seed=417)
    assert a.shape==(100_000,3) and np.all(a[:,0]==1) and np.all(a[:,2]==0)
    assert set(np.unique(a[:,1]))=={2,3}
    assert a[:,1].mean()==pytest.approx(2.5,abs=.01)
    np.testing.assert_array_equal(free_upgrade_rolls([100,250,0],100_000,seed=417),a)
    assert not a.flags.writeable
    np.testing.assert_allclose(skipped_wave_reward_factors(3),[1.1,1.21,1.331])
    with pytest.raises(ValueError):free_upgrade_rolls([1,-1,2],1,seed=1)


def test_defense_and_healing_primitives():
    assert incoming_damage(100,25,50)==25
    assert incoming_damage(1000,90,60)==pytest.approx(40)
    assert incoming_damage(10,90,20)==0
    assert incoming_damage(1000,50,20,.8,.5)==190
    np.testing.assert_allclose(incoming_damage(np.array([100,200]),25,50),[25,100])
    assert heal_capped(20,100,200)==100
    assert heal_capped(150,100,20)==150
    assert heal_capped(0,100,20)==0
    with pytest.raises(ValueError):incoming_damage(10,101,0)


def test_thorns_boss_fleet_and_sharp():
    boss=TYPES.index('Boss');fleet=TYPES.index('Saboteur');basic=TYPES.index('Basic')
    assert thorns_damage(100,100,99,boss)==49.5
    assert thorns_damage(40,100,99,basic)==40
    assert thorns_damage(50,100,100,fleet)==pytest.approx(7.5)
    assert thorns_damage(100,100,20,boss,1,5,1)==pytest.approx(10.5)
    with pytest.raises(ValueError):thorns_damage(101,100,20,boss)


def test_recovery_and_absolute_composed_graph(setup):
    _,c,_,_=setup
    st={'package.enabled':1,level(ws('Utility','Recovery Amount')):300,
        level(ws('Utility','Max Recovery')):500,level(ws('Utility','Recovery Package Chance')):60,
        level(lab('Recovery Package Amount')):20,level(lab('Recovery Package Max')):20,level(lab('Recovery Package Chance')):20,
        level(card('Recovery Package Chance')):7,'card.Recovery Package Chance.equipped':1,
        level(enhancement('Recovery Package +')):10,'package.amount_relic_pp':15,
        level(lab('Package After Boss')):1,level(ws('Defense','Defense Absolute')):5000,
        level(lab('Defense Absolute')):14,'tower.defense_absolute.relic_bonus_pp':32,
        level(card('Fortress')):7,'card.Fortress.equipped':1}
    outputs=['package.amount_fraction','package.max_multiplier','package.chance_pct','package.after_boss','tower.defense_absolute']
    s=session(setup,outputs,st)
    assert s.calculate()==pytest.approx(dict(zip(outputs,[(1.34+.08)*1.15*1.1,(16.5+.2)*1.1,67,1,c.tracks[ws('Defense','Defense Absolute')].effect(5000)*1.42*1.32*2.2])))
    assert s.calculate({'package.enabled':0})['package.max_multiplier']==1


def test_plasma_percent_and_mastery_separate(setup):
    st={level(card('Plasma Cannon')):7,'card.Plasma Cannon.equipped':1,'enemy.type_id':TYPES.index('Boss')}
    s=session(setup,['combat.plasma_pct'],st)
    assert s.calculate()['combat.plasma_pct']==54
    d={'enemy.type_id':TYPES.index('Ray'),level(card('Plasma Cannon','masteryUnlock')):1}
    assert s.calculate(d)['combat.plasma_pct']==pytest.approx(2.7)
    assert s.calculate(d|{level(lab('Plasma Cannon Mastery')):9})['combat.plasma_pct']==27
    assert s.calculate(d|{'enemy.type_id':TYPES.index('Commander')})['combat.plasma_pct']==0
    assert s.calculate(d|{'card.Plasma Cannon.equipped':0})['combat.plasma_pct']==0


def test_contact_trace_no_precontact_hit_after_kill():
    base=dict(defender_hp=100,regen_cap=100,regen_per_s=0,target_hp=100,target_max_hp=100,
              target_dps=10,contacts=[Contact(10,100,1)],horizon=20,thorn_on_lethal=False)
    r=contact_trace(**base);assert r.outcome=='target_killed' and r.time==10 and r.contacts==0 and r.defender_hp==100
    r=contact_trace(**(base|{'target_dps':0,'contacts':[Contact(1,100,1)],'regen_per_s':1000}))
    assert r.outcome=='defender_destroyed' and r.time==1 and r.target_hp==100
    r=contact_trace(**(base|{'target_dps':0,'contacts':[Contact(1,100,1)],'thorn_on_lethal':True}))
    assert r.outcome=='mutual' and r.time==1


def test_contact_trace_regen_between_hits_and_fleet_current_basis():
    r=contact_trace(defender_hp=100,regen_cap=100,regen_per_s=10,target_hp=100,target_max_hp=100,
        target_dps=0,contacts=[Contact(0,60,.5),Contact(3,60,.5)],horizon=10,thorn_on_lethal=False)
    assert r.outcome=='target_killed' and r.defender_hp==10 and r.restored_hp==30 and r.contacts==2
    r=contact_trace(defender_hp=100,regen_cap=100,regen_per_s=0,target_hp=100,target_max_hp=100,
        target_dps=0,contacts=[Contact(0,1,.15,True),Contact(1,1,.15,True)],horizon=2,thorn_on_lethal=False)
    assert r.target_hp==pytest.approx(72.25) and r.outcome=='horizon'


def test_vampire_disables_tower_regen_not_wall(setup):
    st={level(ws('Defense','Health')):1,level(ws('Defense','Health Regen')):1,
        level(lab('Wall Regen')):25,'combat.vampire_beams':2}
    s=session(setup,['tower.hp','tower.regen','wall.regen','combat.vampire_drain_per_s','combat.tower_regen_available','combat.wall_regen_available'],st)
    r=s.calculate()
    assert r['combat.vampire_drain_per_s']==pytest.approx(.04*r['tower.hp'])
    assert r['combat.tower_regen_available']==0
    assert r['combat.wall_regen_available']==r['wall.regen']>0
    assert s.calculate({'combat.vampire_beams':0})['combat.tower_regen_available']==r['tower.regen']
