"""Slot-aware module mechanics on the shared compiled graph (cold tables, hot math).

Raw roll values are observations or explicit hypothetical inputs. Legacy rarity
curves and roll tables are labelled, not asserted to be current game truth.
"""
import json
import math
from pathlib import Path
from types import MappingProxyType
import numpy as np
from .compiled_engine import Engine, Input, Rule
from .compiled_composition import build_composed_model, slot
from .compiled_level_model import level, lab
from .compiled_mechanics import where

ROLES = ('Cannon', 'Armor', 'Generator', 'Core')
UNIQUE_RANKS = ('None', 'Epic', 'Legendary', 'Mythic', 'Ancestral')
ALIASES = {'Critical Chance':'Crit Chance','Critical Factor':'Crit Factor','Thorn Damage':'Thorns Damage',
           'Super Crit Mult':'Super Crit Multi','Rend Armor Mult':'Rend Armor Multi','Max Rend Armor Mult':'Max Rend Armor Multi'}
CURVE_SOURCE = 'legacy KB module-main-effect-bases.csv / module-base-stat-values.csv; Rend 1.8.4 rounded anchors'
ROLL_SOURCE = 'explicit raw rolls, legacy KB roll type vocabulary; operating slot unlock thresholds'
UNIQUE_SOURCE = 'Rend 1.8.4 uniqueEffect.byRarity; assist effective rarity cap conditional'


def _any(x):
    return bool(np.any(x)) if isinstance(x, np.ndarray) else bool(x)


def _int(x):
    return x.astype(np.intp) if isinstance(x, np.ndarray) else int(x)


def _at(table, *args):
    v = table[tuple(_int(a) for a in args)]
    return v if isinstance(v, np.ndarray) else float(v)


def _freeze(table):
    table.setflags(write=False)
    return table


def _rarity_name(name):
    return str(name).replace(' Star', '*').strip()


class ModuleTables:
    def __init__(self, data):
        if data.get('schema_version') != 1:
            raise ValueError('unsupported module table schema')
        self.catalog_version, self.game_version = data['catalog_version'], data['game_version']
        self.rarity_names = ('None',) + tuple(row[0] for row in data['base'])
        if len(set(self.rarity_names)) != len(self.rarity_names):
            raise ValueError('duplicate rarity')
        self.rarity_ids = MappingProxyType({n:i for i,n in enumerate(self.rarity_names)})
        base = {r[0]:r[1:] for r in data['base']}
        steps = data['steps']
        self.unlock_levels = tuple(data['unlock_levels'])
        if self.unlock_levels != (1,1,41,101,141,161,201,241):
            raise ValueError('unexpected substat thresholds')
        if not steps or steps[0][0]!=1 or any(a[0]>=b[0] for a,b in zip(steps,steps[1:])):
            raise ValueError('invalid module curve')
        starts = [int(s[0]) for s in steps]+[300]
        self.curves = {}
        self.unique_rank = np.zeros(len(self.rarity_names), dtype=int)
        for i,n in enumerate(self.rarity_names):
            for j,r in enumerate(UNIQUE_RANKS[1:],1):
                if n.startswith(r):self.unique_rank[i]=j
        _freeze(self.unique_rank)
        for i,role in enumerate(ROLES):
            table=np.ones((len(self.rarity_names),301))
            for k,name in enumerate(self.rarity_names[1:],1):
                star=int(name.split(' ')[1][0]) if name.startswith('Ancestral ') else 0
                b=base['Ancestral' if star else name][i]
                for l in range(1,301):
                    amount=b+sum(max(0,min(l,z)-a)*s[i+1] for a,z,s in zip(starts,starts[1:],steps))
                    table[k,l]=round(1+amount*(1+.04*star),3)
            self.curves[role]=_freeze(table)
        self.modules={}; self.roll_names={}; self.roll_units={}; self.legacy_rolls={}; self.unique={}
        for role in ROLES:
            entries=sorted((r for r in data['uniques'] if r['role'].lower()==role.lower()),key=lambda r:r['name'])
            names=('None',)+tuple(e['name'] for e in entries)
            if len(set(names))!=len(names):raise ValueError('duplicate module name')
            self.modules[role]=names
            self.unique[role]={}
            for e in entries:
                values={r:v for r,v in e['values']}
                if values and set(values)!=set(UNIQUE_RANKS[1:]):raise ValueError('incomplete unique rank table')
                if values:self.unique[role][e['name']]=_freeze(np.array([0.]+[values[r] for r in UNIQUE_RANKS[1:]],dtype=float))
            rolls=[r for r in data['rolls'] if r[0]==role]
            kinds=sorted(set(r[1] for r in rolls))
            self.roll_names[role]=('None',)+tuple(kinds)
            for _,name,rarity,val,unit in rolls:
                key=role,name
                old=self.roll_units.setdefault(key,unit)
                if old!=unit or not math.isfinite(val):raise ValueError('inconsistent roll unit/value')
                roll=role,name,rarity
                if roll in self.legacy_rolls:raise ValueError('duplicate roll row')
                self.legacy_rolls[roll]=float(val)
    @classmethod
    def load(cls,path):return cls(json.loads(Path(path).read_text(encoding='utf-8')))
    def rarity_id(self,name):return self.rarity_ids[_rarity_name(name)]
    def module_id(self,role,name):return self.modules[role].index(name)
    def roll_id(self,role,name):return self.roll_names[role].index(ALIASES.get(name,name))
    def legacy_roll(self,role,name,rarity):
        name=ALIASES.get(name,name)
        return self.roll_id(role,name),self.legacy_rolls[role,name,rarity]
    def main(self,role,rarity,operating_level):
        if isinstance(operating_level,bool) or not isinstance(operating_level,(int,np.integer)) or not 1<=operating_level<=300:
            raise ValueError('operating level outside curve')
        return _at(self.curves[role],self.rarity_id(rarity),operating_level)


def build_module_model(catalog,tables):
    if (catalog.version,catalog.game_version)!=(tables.catalog_version,tables.game_version):raise ValueError('module/catalog version mismatch')
    parent=build_composed_model(catalog);inputs,rules=dict(parent.inputs),dict(parent.rules)
    def add(name,deps,fn,unit,source=ROLL_SOURCE,status='conditional_model'):
        inputs.pop(name,None);rules[name]=Rule(tuple(deps),fn,unit,source,status);return name
    def primitive(name,unit,low=0.,high=np.inf,integer=False):
        inputs[name]=Input(unit,low,high,integer);return name
    def raw_name(role,side,stat):return f'module.{role.lower()}.{side}.raw.{stat}'
    def effective_name(role,stat):return f'module.{role.lower()}.effective.{stat}'
    for role in ROLES:
        pre='module.'+role.lower()
        cap=primitive(pre+'.assist_unique_rank','rank',high=4,integer=True)
        for side in ('primary','assist'):
            p=f'{pre}.{side}';k=slot(role,side)
            if k not in catalog.tracks:raise ValueError(f'missing slot track: {k}')
            mid=primitive(p+'.module_id','id',high=len(tables.modules[role])-1,integer=True)
            rarity=primitive(p+'.rarity_id','id',high=len(tables.rarity_names)-1,integer=True)
            lv=level(k)
            def enabled(m,r,l):
                if _any(((m>0)!=(r>0))|((m>0)&(l<1))):raise ValueError('invalid equipped module/rarity/level')
                return 1.*(m>0)
            gate=add(p+'.equipped',[mid,rarity,lv],enabled,'bool')
            def multiplier(r,l,g,table=tables.curves[role]):return where(g>0,_at(table,r,l),1.)
            m=add(p+'.curve_multiplier',[rarity,lv,gate],multiplier,'x',CURVE_SOURCE,'legacy_curve_unverified_current')
            if side=='primary':
                # No published exact ordering for the new primary bonus lab. Do not
                # silently assume whether it scales the bonus or the whole multiplier.
                key=lab('Primary Module Bonus - '+role)
                if key not in catalog.tracks:raise ValueError(f'missing primary bonus lab {key}')
                def primary(x,n,g):
                    if _any((n>0)&(g>0)):raise ValueError('primary bonus lab composition not yet verified')
                    return x
                add(pre+'.primary_full_multiplier',[m,level(key),gate],primary,'x',CURVE_SOURCE+'; nonzero primary bonus lab unsupported','legacy_curve_unverified_current')
            else:
                add(pre+'.assist_full_multiplier',[m],lambda x:x,'x',CURVE_SOURCE,'legacy_curve_unverified_current')
                add(pre+'.assist_equipped',[gate],lambda x:x,'bool')
            rk=add(p+'.natural_unique_rank',[rarity,gate],lambda r,g:where(g>0,_at(tables.unique_rank,r),0.),'rank',UNIQUE_SOURCE)
            if side=='assist':add(p+'.unique_rank',[rk,cap],lambda r,c:np.minimum(r,c) if isinstance(r,np.ndarray) or isinstance(c,np.ndarray) else min(r,c),'rank',UNIQUE_SOURCE)
            else:add(p+'.unique_rank',[rk],lambda r:r,'rank',UNIQUE_SOURCE)
            roll_deps=[]
            for i in range(1,9):
                roll_deps.extend([primitive(f'{p}.roll.{i}.id','id',high=len(tables.roll_names[role])-1,integer=True),primitive(f'{p}.roll.{i}.value','raw',low=-np.inf)])
            for stat in tables.roll_names[role][1:]:
                rid=tables.roll_id(role,stat)
                def total(l,g,*rolls,rid=rid,thresholds=tables.unlock_levels):
                    v=0.
                    for j,t in enumerate(thresholds):
                        r,x=rolls[2*j:2*j+2];v+=where((l>=t)&(g>0)&(r==rid),x,0.)
                    return v
                add(raw_name(role,side,stat),[lv,gate,*roll_deps],total,tables.roll_units[role,stat])
        for stat in tables.roll_names[role][1:]:
            add(effective_name(role,stat),[raw_name(role,'primary',stat),raw_name(role,'assist',stat),pre+'.substat_efficiency'],lambda p,a,e:p+a*e,tables.roll_units[role,stat])
        for name,values in tables.unique[role].items():
            mid=tables.module_id(role,name);base=f'{pre}.unique.{name}'
            def active(p,pr,a,ar,mid=mid):
                x=(p==mid)&(pr>0);y=(a==mid)&(ar>0)
                if _any(x&y):raise ValueError('duplicate active unique effect requires stacking rule')
                return where(x,pr,where(y,ar,0.))
            rank=add(base+'.rank',[pre+'.primary.module_id',pre+'.primary.unique_rank',pre+'.assist.module_id',pre+'.assist.unique_rank'],active,'rank',UNIQUE_SOURCE)
            add(base+'.enabled',[rank],lambda r:1.*(r>0),'bool',UNIQUE_SOURCE)
            add(base+'.value',[rank],lambda r,v=values:_at(v,r),'catalog_raw',UNIQUE_SOURCE)
    # Feed the existing composed panel terms, without duplicating modifier arithmetic.
    mapping=[('tower.crit_factor','Cannon','Crit Factor'),('tower.crit_chance','Cannon','Crit Chance'),
             ('tower.regen','Armor','Health Regen'),('tower.defense','Armor','Defense'),('tower.thorns','Armor','Thorns Damage'),
             ('wall.ratio','Armor','Wall Health'),('economy.coins_per_kill','Generator','Coins / Kill Bonus')]
    mapping += [(f'free_upgrade.{kind.lower()}_pct','Generator',f'Free {kind} Upgrade') for kind in ('Attack','Defense','Utility')]
    for name,role,stat in mapping:
        for side in ('primary','assist'):
            key=f'{name}.{side}_substat';unit=inputs[key].unit
            add(key,[raw_name(role,side,stat)],lambda v:v,unit)
    speed = rules['tower.attack_speed']
    def speed_with_module_gate(*values):
        if _any(values[-1] != 0):
            raise ValueError('active Attack Speed module roll composition not yet verified')
        return speed.function(*values[:-1])
    add('tower.attack_speed', (*speed.inputs, effective_name('Cannon', 'Attack Speed')),
        speed_with_module_gate, speed.unit, speed.source + '; active cannon roll unsupported', speed.status)
    # The existing level model takes an effective additive term; explicitly separate
    # other sources from module rolls. Count rounding is not assumed: existing
    # quantity validation rejects fractional combined counts.
    for name,stat in [('cl.multiplier','Chain Lightning - Damage'),('cl.quantity','Chain Lightning - Quantity'),('cl.chance_pct','Chain Lightning - Chance'),('cf.duration','Chrono Field - Duration'),('cf.period','Chrono Field - Cooldown'),('cf.slow_uncapped_pct','Chrono Field - Speed Reduction'),('gt.duration','Golden Tower - Duration'),('gt.period','Golden Tower - Cooldown'),('gt.multiplier','Golden Tower - Bonus'),('bh.duration','Black Hole - Duration'),('bh.period','Black Hole - Cooldown'),('dw.period','Death Wave - Cooldown'),('sl.angle','Spotlight - Angle'),('sl.multiplier','Spotlight - Bonus')]:
        key=name+'.resolved_additive';unit=inputs[key].unit
        other=primitive(name+'.other_additive',unit,low=-np.inf)
        add(key,[other,effective_name('Core',stat)],lambda a,b:a+b,unit)
    other=primitive('cl.multiplier.other_factor','x')
    add('cl.multiplier.resolved_factor',[other,'module.core.main_factor'],lambda a,b:a*b,'x',CURVE_SOURCE)
    # Selected unique mechanics consume current rarity values. Keep explicit state
    # (package arrivals, actual target shock stacks, trigger counts) in their existing nodes.
    def unique(role,name,suffix):return f'module.{role.lower()}.unique.{name}.{suffix}'
    for dest,role,name,field,scale,unit in [
        ('bhd.equipped','Generator','Black Hole Digestor','enabled',1.,'bool'),
        ('bhd.bonus_per_trigger','Generator','Black Hole Digestor','value',.01,'fraction'),
        ('gcomp.reduction','Generator','Galaxy Compressor','value',1.,'s'),
        ('mvn.enabled','Core','Multiverse Nexus','enabled',1.,'bool'),
        ('mvn.offset','Core','Multiverse Nexus','value',1.,'s'),
        ('cl.dc.enabled','Core','Dimension Core','enabled',1.,'bool'),
        ('cl.dc.stack_cap','Core','Dimension Core','value',1.,'count')]:
        add(dest,[unique(role,name,field)],lambda v,s=scale:v*s,unit,UNIQUE_SOURCE)
    sf=add('wall.sharp_fortitude_factor',[unique('Armor','Sharp Fortitude','rank'),unique('Armor','Sharp Fortitude','value')],lambda r,v:where(r>0,v,1.),'x',UNIQUE_SOURCE)
    add('wall.multiplier',[primitive('wall.other_multiplier','x'),sf],lambda a,b:a*b,'x',UNIQUE_SOURCE)
    add('wall.regen',['tower.regen','wall.regen_pct',sf],lambda r,p,s:r*p/100*s,'hp/s',UNIQUE_SOURCE+'; Sharp Fortitude multiplies wall regen')
    e=Engine(inputs,rules);e.catalog_version=catalog.version;e.game_version=catalog.game_version
    return e
