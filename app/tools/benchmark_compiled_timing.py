"""Benchmark 100k perk/periodic candidates and actual event-clock traces."""
import json
import time
from pathlib import Path
import numpy as np
from qe.compiled_catalog import Catalog
from qe.compiled_modules import ModuleTables
from qe.compiled_timing import (Clock,trace_clocks,overlap_seconds,periodic_active_seconds,
    build_timing_model,sample_packages)
from qe.compiled_level_model import level,lab
from qe.compiled_run_mechanics import perk


def median_ms(fn,repeats=5):
    samples=[]
    for _ in range(repeats):
        start=time.perf_counter();fn();samples.append(time.perf_counter()-start)
    return float(np.median(samples)*1000)


def main():
    root=Path(__file__).resolve().parents[2];d=root/'kb/global-rules/tables';index=d/'rend-catalog-index-v1.8.4.json'
    catalog=Catalog.load_many(index,sorted(p for p in d.glob('rend-*-v1.8.4.json') if p!=index))
    tables=ModuleTables.load(root/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    engine=build_timing_model(catalog,tables)
    outputs=('perk.total.health_factor','perk.total.damage_factor','perk.total.regen_factor','perk.total.coins_factor',
             'perk.standard.defense_pp','perk.standard.free_upgrade_pp','perk.standard.wave_requirement_fraction',
             'perk.total.boss_specific_health_factor')
    required=set(engine._order(outputs))&engine.inputs.keys()
    state={k:0 for k in required}
    state.update({'run.perks_allowed':1,level(lab('Unlock Perks')):1,level(lab('Standard Perks Bonus')):25,level(lab('Improve Trade-off Perks')):10})
    s=engine.compile(state,outputs)
    rng=np.random.default_rng(417);n=100_000
    changes={level(perk(k)):rng.integers(0,6,n) for k in (0,1,2,3,8,9)}
    changes.update({level(perk(10)):rng.integers(0,4,n),level(perk(41)):rng.integers(0,2,n),level(lab('Standard Perks Bonus')):rng.integers(0,26,n)})
    # Unique rows guaranteed by enumerated 0..99999 encoded through mixed radices.
    ids=np.arange(n)
    for k in (0,1,2,3,8,9,10,41):
        base=4 if k==10 else 2 if k==41 else 6
        changes[level(perk(k))]=ids%base;ids=ids//base
    # 6^6 * 4 * 2 = 373248 different rows.
    b=s.batch(changes)
    for i in (0,1,n//2,n-1):
        expected=s.calculate_full({k:v[i] for k,v in changes.items()})
        for k,v in expected.items():np.testing.assert_allclose(b[k][i],v)
    perk_ms=median_ms(lambda:s.batch(changes))
    # Periodic arithmetic on 100k different periods, no event allocation.
    periods=np.linspace(40,160,n);durations=np.linspace(20,70,n)
    periodic_ms=median_ms(lambda:periodic_active_seconds(periods,durations,periods,3600.))
    # Actual one-hour event traces, common random opportunities and changing periods.
    events=sample_packages(np.arange(30,3600,30),.8,np.zeros(119,dtype=bool),seed=417)
    def event_batch():
        total=0.
        for i in range(1000):
            p=50.+i/100.
            traces=trace_clocks([Clock('gt',p,42,p,True,'extend'),Clock('bh',p,32,p,True),
                                Clock('bot',50,27,50,False)],3600,events,20)
            total+=overlap_seconds(traces['gt'],traces['bh'])
        return total
    event_ms=median_ms(event_batch,3)
    print(json.dumps({'catalog_tracks':len(catalog.tracks),'registered_rules':len(engine.rules),'perk_outputs':len(outputs),
        'perk_compiled_rules':len(s._ops),'perk_candidates':n,'perk_batch_ms_median':perk_ms,
        'periodic_candidates':n,'periodic_batch_ms_median':periodic_ms,
        'event_scenarios':1000,'event_clocks':3,'event_horizon_seconds':3600,
        'common_regular_packages':len(events),'event_batch_ms_median':event_ms},indent=2))


if __name__=='__main__':main()
