"""Reproduce composed-model throughput on a synthetic, versioned catalog workload."""
import argparse
import json
from pathlib import Path
import platform
import time
import numpy as np
from qe.compiled_catalog import Catalog
from qe.compiled_composition import build_composed_model, enhancement, ws, slot, card
from qe.compiled_level_model import level, lab


OUTPUTS = ('tower.damage','tower.hp','tower.regen','tower.attack_speed','tower.crit_factor',
           'tower.defense_pct','tower.crit_chance_raw_pct','tower.thorns_pct','wall.ratio_pct',
           'economy.coins_per_kill_base','free_upgrade.attack_pct','free_upgrade.defense_pct',
           'free_upgrade.utility_pct','free_upgrade.expected_triggers_per_roll','bhd.expected_multiplier')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--catalog-dir',type=Path,default=Path(__file__).resolve().parents[2]/'kb/global-rules/tables')
    p.add_argument('--projected',action='store_true',help='Explicit local projected index.json/ladders.json fixture')
    a=p.parse_args();d=a.catalog_dir
    if a.projected:
        c=Catalog.load(d/'index.json',d/'ladders.json')
    else:
        index=d/'rend-catalog-index-v1.8.4.json'
        c=Catalog.load_many(index, sorted(x for x in d.glob('rend-*-v1.8.4.json') if x!=index))
    start=time.perf_counter();e=build_composed_model(c)
    required=set(e._order(OUTPUTS))&e.inputs.keys()
    # This is a synthetic benchmark, not a saved account or an implicit default policy.
    st={k:(1. if e.inputs[k].unit=='x' else 0.) for k in required}
    for domain,name,n in [('Attack','Damage',1),('Attack','Attack Speed',1),('Attack','Critical Factor',1),('Attack','Critical Chance',79),('Defense','Health',1),('Defense','Health Regen',1),('Defense','Defense Percent',99),('Defense','Thorns',99),('Defense','Wall Health',1),('Utility','Coins / Kill Bonus',149),('Utility','Free Attack Upgrade',99),('Utility','Free Defense Upgrade',99),('Utility','Free Utility Upgrade',99)]:
        st[level(ws(domain,name))]=n
    for name,n in [('Damage',1),('Health',68),('Health Regen',87),('Attack Speed',1),('Critical Factor',1),('Defense %',28),('Wall Health',50),('Coins / Kill Bonus',1),('Damage Mastery',9),('Assist Module Substats - Generator',1)]:
        st[level(lab(name))]=n
    st.update({level(card('Damage')):7,'card.Damage.equipped':1,level(card('Damage','masteryUnlock')):1,
               level(card('Free Upgrades')):7,'card.Free Upgrades.equipped':1,
               level(slot('Generator','substatEfficiency')):15,'module.generator.assist_equipped':1,
               level(enhancement('Damage +')):60,level(enhancement('Free Upgrades +')):36,
               'bhd.equipped':1,'bhd.roll_events_per_landed_wave':2,'bhd.bonus_per_trigger':.1})
    s=e.compile(st,OUTPUTS);cold_ms=(time.perf_counter()-start)*1000
    n=100000;rng=np.random.default_rng(417)
    changes={'tower.damage.runtime_factor':np.linspace(1,2,n),level(enhancement('Damage +')):rng.choice([60,61],n),
             level(lab('Health')):rng.choice([68,69],n),level(lab('Health Regen')):rng.choice([87,88],n),
             level(enhancement('Free Upgrades +')):rng.choice([36,37],n),'free_upgrade.attack_pct.primary_substat':rng.uniform(0,12,n)}
    t=[]
    for _ in range(7):
        start=time.perf_counter();batch=s.batch(changes);t.append(time.perf_counter()-start)
    for i in (0,1,n//2,n-1):
        f=s.calculate_full({k:v[i] for k,v in changes.items()})
        for k,v in f.items():np.testing.assert_allclose(batch[k][i],v)
    times={}
    for name,fn in [('incremental',s.calculate),('full',s.calculate_full)]:
        trials=[]
        for _ in range(3):
            start=time.perf_counter()
            for i in range(5000):fn({k:v[i] for k,v in changes.items()})
            trials.append((time.perf_counter()-start)/5000*1e6)
        times[name+'_us_median']=float(np.median(trials))
    print(json.dumps({'catalog_tracks':len(c.tracks),'registered_rules':len(e.rules),'compiled_rules':len(s._ops),
                      'runtime_linked_tracks':sum(r['status']=='runtime_linked' for r in c.coverage(e)),
                      'projected':a.projected,'outputs':len(OUTPUTS),'candidates':n,'batch_ms_median':float(np.median(t)*1000),
                      'cold_model_session_ms':cold_ms,**times,'python':platform.python_version(),'numpy':np.__version__},indent=2))


if __name__=='__main__':main()
