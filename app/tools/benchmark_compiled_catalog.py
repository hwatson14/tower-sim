"""Benchmark distinct level-driven candidates; synthetic composition, real catalog rows."""
import argparse
import json
from pathlib import Path
import platform
import time
import numpy as np
from qe.compiled_catalog import Catalog
from qe.compiled_account import AccountLevels
from qe.compiled_level_model import build_level_model, compile_account, lab, uw, level


def main():
    parser=argparse.ArgumentParser()
    root=Path(__file__).resolve().parents[2]/'kb/global-rules/tables'
    parser.add_argument('--index',type=Path,default=root/'rend-catalog-index-v1.8.4.json')
    parser.add_argument('--ladders',type=Path,default=root/'rend-mechanic-slice-v1.8.4.json')
    args=parser.parse_args()
    catalog=Catalog.load(args.index,args.ladders)
    start=time.perf_counter()
    engine=build_level_model(catalog)
    damage=uw('Chain Lightning','Damage'); chance=uw('Chain Lightning','Chance %'); qty=uw('Chain Lightning','Quantity'); regen=lab('Wall Regen')
    snapshot=AccountLevels('synthetic benchmark','2026-12-07T00:00:00Z',catalog.version,catalog.game_version,{damage:19,chance:9,qty:3,regen:25,lab('Wall Fortification'):49,lab('Chrono Field Reduction %'):30,lab('Chrono Field Damage Reduction'):1,lab('Chrono Field Duration'):30,uw('Chrono Field','Duration'):15,uw('Chrono Field','Cooldown'):12})
    outputs=['cl.damage_per_hit','cl.expected_dps','wall.regen','wall.hp_final','cf.duration','cf.mean_dr_fraction',damage.prefix+'/list_cost',regen.prefix+'/list_cost']
    session=compile_account(engine,snapshot,outputs,modifiers={'tower.damage':100,'cl.enabled':1,'cl.eligible_hits_per_s':2,'cl.multiplier.resolved_additive':0,'cl.multiplier.resolved_factor':1,'cl.quantity.resolved_additive':0,'cl.chance_pct.resolved_additive':0,'tower.regen':100,'wall.regen_pct.resolved_additive':0,'tower.hp':1000,'wall.ratio_pct':100,'wall.multiplier':1,'cf.duration.resolved_additive':0,'cf.period.resolved_additive':0,'cf.enabled':1})
    cold_ms=(time.perf_counter()-start)*1e3
    rng=np.random.default_rng(417)
    n=100_000
    changes={level(damage):rng.integers(19,22,n),level(chance):rng.integers(9,12,n),level(qty):rng.integers(3,5,n),level(regen):rng.integers(25,27,n),'tower.damage':np.linspace(100,1e9,n)}
    timings=[]
    for _ in range(7):
        start=time.perf_counter(); result=session.batch(changes); timings.append(time.perf_counter()-start)
    for i in (0,1,n//2,n-1):
        for k,v in session.calculate_full({k:a[i] for k,a in changes.items()}).items():
            np.testing.assert_allclose(result[k][i],v)
    scalars={k:v[:10000] for k,v in changes.items()}
    times={}
    for label,fn in [('delta',session.calculate),('full',session.calculate_full)]:
        samples=[]
        for _ in range(5):
            start=time.perf_counter()
            for i in range(10000): fn({k:v[i] for k,v in scalars.items()})
            samples.append((time.perf_counter()-start)/10000*1e6)
        times[label+'_us_median']=float(np.median(samples))
    coverage=catalog.coverage(engine)
    print(json.dumps({'catalog_version':catalog.version,'inventory_tracks':len(coverage),'loaded_tracks':len(catalog.tracks),'runtime_linked_tracks':sum(r['status']=='runtime_linked' for r in coverage),'model_rules':len(engine.rules),'requested_outputs':len(outputs),'cold_compile_ms':cold_ms,'batch_candidates':n,'batch_ms_median':float(np.median(timings)*1e3),**times,'python':platform.python_version(),'numpy':np.__version__},indent=2))


if __name__=='__main__':
    main()
