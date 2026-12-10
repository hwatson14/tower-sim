"""Reproducible enemy/wave/combat workloads, not complete battle simulations."""
import argparse
import json
import time
from pathlib import Path
import numpy as np
from qe.compiled_catalog import Catalog
from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_sdk_wave import SDKWaveFormula,SDKEnemyCurves
from qe.compiled_modules import ModuleTables
from qe.compiled_wave import EnemyCurves,TYPES
from qe.compiled_combat import build_combat_model,Contact,contact_trace
from qe.compiled_composition import ws,card,enhancement
from qe.compiled_level_model import level,lab


def median_ms(fn,repeats=5):
    times=[]
    for _ in range(repeats):
        t=time.perf_counter();fn();times.append(time.perf_counter()-t)
    return float(np.median(times)*1000)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--complete-sdk',action='store_true')
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[2];d=root/'kb/global-rules/tables';i=d/'rend-catalog-index-v1.8.4.json'
    c=load_complete_rend_catalog(d) if args.complete_sdk else Catalog.load_many(i,sorted(p for p in d.glob('rend-*-v1.8.4.json') if p!=i))
    m=ModuleTables.load(root/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    start=time.perf_counter()
    curves=SDKEnemyCurves(SDKWaveFormula.load(root/'kb/enemies/tables/sdk-wave-profile-v4.0.0.json'),max_wave=100000) if args.complete_sdk else EnemyCurves.load(root/'kb/enemies/tables')
    curve_cold_ms=(time.perf_counter()-start)*1000
    e=build_combat_model(c,m,curves)
    outputs=('wave.attack','wave.health','wave.attack_carry_ticks','wave.health_carry_ticks',
             'enemy.base_health','enemy.base_attack','enemy.max_health','enemy.nominal_attack',
             'combat.raw_hit','combat.hit_damage','combat.thorns_damage','combat.plasma_damage')
    required=set(e._order(outputs))&e.inputs.keys()
    st={k:1. if e.inputs[k].unit=='wave' or (e.inputs[k].unit=='x' and not any(w in k for w in ('additive','substat','.roll.'))) else 0. for k in required}
    st.update({'els.enabled':1,'enemy.interpolate':int(not args.complete_sdk),'enemy.type_id':TYPES.index('Boss'),
               level(ws('Utility','Enemy Attack Level Skip')):499,level(ws('Utility','Enemy Health Level Skip')):399,
               level(ws('Defense','Defense Percent')):99,level(ws('Defense','Defense Absolute')):5000,
               level(ws('Defense','Thorns')):99,level(lab('Defense %')):50,level(lab('Defense Absolute')):25,
               'combat.heat_up_applies':1,'combat.pre_defense_remaining':1,'combat.post_defense_remaining':.75,
               'combat.thorns_remaining':1,'combat.plasma_remaining':1,'combat.target_current_hp':1,
               level(card('Plasma Cannon')):7,'card.Plasma Cannon.equipped':1})
    s=e.compile({k:v for k,v in st.items() if k in required},outputs)
    n=100_000;rng=np.random.default_rng(417)
    changes={'wave.target_display':np.arange(1,n+1),'enemy.column_id':rng.integers(0,len(curves.columns) if args.complete_sdk else 21,n),
             'enemy.type_id':rng.integers(0,len(TYPES),n),'combat.prior_enemy_hits':rng.integers(0,20,n),
             level(ws('Utility','Enemy Attack Level Skip')):rng.integers(0,700,n),
             level(ws('Utility','Enemy Health Level Skip')):rng.integers(0,700,n)}
    b=s.batch(changes)
    for j in (0,1,n//2,n-1):
        f=s.calculate_full({k:v[j] for k,v in changes.items()})
        for k,v in f.items():np.testing.assert_allclose(b[k][j],v)
    batch_ms=median_ms(lambda:s.batch(changes))
    times={}
    for name,fn in [('incremental',s.calculate),('full',s.calculate_full)]:
        def run():
            for j in range(2000):fn({k:v[j] for k,v in changes.items()})
        times[name+'_us_median']=median_ms(run,3)*1000/2000
    def traces():
        for j in range(1000):
            contact_trace(defender_hp=10000,regen_cap=10000,regen_per_s=5,target_hp=10000+j,
                          target_max_hp=11000,target_dps=2,
                          contacts=tuple(Contact(k*2,20+k,.01) for k in range(50)),horizon=100,thorn_on_lethal=False)
    print(json.dumps(dict(complete_sdk=args.complete_sdk,curve_cold_ms=curve_cold_ms,catalog_rows=sum(len(t.rows) for t in c.tracks.values()),catalog_tracks=len(c.tracks),registered_rules=len(e.rules),compiled_rules=len(s._ops),
        outputs=len(outputs),candidates=n,batch_ms_median=batch_ms,contact_scenarios=1000,
        max_contacts_per_scenario=50,contact_batch_ms_median=median_ms(traces,3),**times),indent=2))


if __name__=='__main__':main()
