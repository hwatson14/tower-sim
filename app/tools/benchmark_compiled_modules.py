"""Reproducible module/derived-stat batch benchmark; synthetic states, not full runs."""
import argparse
import json
import platform
import time
from pathlib import Path
import numpy as np
from qe.compiled_catalog import Catalog
from qe.compiled_modules import ModuleTables, build_module_model
from qe.compiled_composition import slot, ws
from qe.compiled_level_model import level, lab, uw

OUTPUTS=('module.armor.main_factor','module.armor.effective.Health Regen','module.armor.effective.Defense',
         'module.armor.effective.Wall Health','tower.hp','tower.regen','wall.hp_final','wall.regen','tower.defense_pct',
         'module.core.main_factor','cl.multiplier','cl.chance_pct','gt.period','mvn.offset','gcomp.reduction','bhd.bonus_per_trigger')


def main():
    p=argparse.ArgumentParser();p.add_argument('--projected',type=Path);args=p.parse_args()
    root=Path(__file__).resolve().parents[2]
    if args.projected:
        d=args.projected;c=Catalog.load(d/'index.json',d/'ladders.json');t=ModuleTables.load(d/'module-mechanics.json')
    else:
        d=root/'kb/global-rules/tables';i=d/'rend-catalog-index-v1.8.4.json';c=Catalog.load_many(i,sorted(x for x in d.glob('rend-*-v1.8.4.json') if x!=i));t=ModuleTables.load(root/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    start=time.perf_counter();e=build_module_model(c,t);required=set(e._order(OUTPUTS))&e.inputs.keys()
    state={k:1. if e.inputs[k].unit=='x' else 0. for k in required}
    def equip(role,side,name,lvl,rarity='Ancestral'):
        pre=f'module.{role.lower()}.{side}';state.update({pre+'.module_id':t.module_id(role,name),pre+'.rarity_id':t.rarity_id(rarity),level(slot(role,side)):lvl})
    def roll(role,side,n,name,value):
        pre=f'module.{role.lower()}.{side}.roll.{n}';state.update({pre+'.id':t.roll_id(role,name),pre+'.value':value})
    equip('Armor','primary','Sharp Fortitude',200);equip('Armor','assist','Negative Mass Projector',173)
    equip('Core','primary','Multiverse Nexus',201);equip('Core','assist','Dimension Core',171)
    equip('Generator','primary','Black Hole Digestor',201);equip('Generator','assist','Galaxy Compressor',173)
    roll('Armor','primary',1,'Health Regen',400);roll('Armor','primary',7,'Defense',8);roll('Armor','primary',8,'Wall Health',120)
    roll('Armor','assist',1,'Health Regen',400);roll('Core','primary',1,'Chain Lightning - Chance',15);roll('Core','primary',7,'Chain Lightning - Damage',250)
    roll('Core','assist',1,'Golden Tower - Cooldown',-12)
    state.update({level(ws('Defense','Health')):1,level(ws('Defense','Health Regen')):1,level(ws('Defense','Wall Health')):1,level(ws('Defense','Defense Percent')):99,level(lab('Wall Regen')):25,level(lab('Wall Fortification')):49,level(uw('Chain Lightning','Damage')):19,level(uw('Chain Lightning','Chance %')):9,level(uw('Golden Tower','Cooldown')):18,'cl.multiplier.other_additive':0.,'cl.multiplier.other_factor':1.,level(slot('Armor','substatEfficiency')):10,level(slot('Armor','multiplierEfficiency')):5,level(slot('Core','substatEfficiency')):34,level(slot('Core','multiplierEfficiency')):20,'module.generator.assist_unique_rank':1,'module.core.assist_unique_rank':1})
    s=e.compile({k:v for k,v in state.items() if k in required},OUTPUTS);cold=(time.perf_counter()-start)*1000
    n=100_000;rng=np.random.default_rng(417);changes={level(slot('Armor','primary')):rng.integers(160,301,n),level(slot('Armor','substatEfficiency')):rng.integers(2,71,n),'module.armor.assist.roll.1.value':np.linspace(1,400,n),level(slot('Core','primary')):rng.integers(160,301,n),'module.core.primary.roll.7.value':rng.uniform(0,250,n),'module.generator.assist_unique_rank':rng.integers(1,5,n)}
    ts=[]
    for _ in range(7):
        st=time.perf_counter();b=s.batch(changes);ts.append(time.perf_counter()-st)
    for i in (0,1,n//2,n-1):
        f=s.calculate_full({k:v[i] for k,v in changes.items()})
        for k,v in f.items():np.testing.assert_allclose(b[k][i],v)
    results={}
    for name,fn in [('incremental',s.calculate),('full',s.calculate_full)]:
        samples=[]
        for _ in range(3):
            st=time.perf_counter()
            for i in range(5000):fn({k:v[i] for k,v in changes.items()})
            samples.append((time.perf_counter()-st)/5000*1e6)
        results[name+'_us_median']=float(np.median(samples))
    print(json.dumps(dict(projected=bool(args.projected),catalog_tracks=len(c.tracks),registered_rules=len(e.rules),compiled_rules=len(s._ops),outputs=len(OUTPUTS),candidates=n,batch_ms_median=float(np.median(ts)*1000),cold_model_session_ms=cold,python=platform.python_version(),numpy=np.__version__,**results),indent=2))


if __name__=='__main__':main()
