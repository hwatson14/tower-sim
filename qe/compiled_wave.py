"""Wave and enemy numerical mechanics on the compiled calculation graph.

Retained enemy tables are sparse historical reference anchors, not a newly
verified game curve. Interpolation requires explicit permission. No extrapolation.
Deterministic level-skip carry uses a declared fixed-point model, not RNG.
"""
import csv
from dataclasses import dataclass
import math
from pathlib import Path
from types import MappingProxyType
import numpy as np

from .compiled_engine import Engine, Input, Rule
from .compiled_catalog import TrackId
from .compiled_composition import ws, enhancement, vault, card
from .compiled_level_model import level, effect, lab
from .compiled_timing import build_timing_model
from .compiled_mechanics import maximum, minimum, where

# One percentage point = 1,000,000 model ticks (fraction precision 1e-8).
# The game's internal accumulator precision is not independently known.
SKIP_SCALE=100_000_000
MAX_WAVE=1_000_000
TYPES=('Basic','Fast','Tank','Ranged','Protector','Boss','Vampire','Ray','Scatter','Saboteur','Commander','Overcharge')
HEALTH_FACTORS=np.array([1.,1.,5.,1.,.6,20.,2.,1.,2.,20.,20.,20.])
HEALTH_FACTORS.setflags(write=False)
HEALTH_LABS=('Common Enemy Health','Fast Enemy Health','Tank Enemy Health','Ranged Enemy Health','Protector Health','Boss Health',
             'Vampire Enemy Health','Ray Enemy Health','Scatter Enemy Health','Saboteur Enemy Health','Commander Enemy Health','Overcharge Enemy Health')
ATTACK_LABS=('Common Enemy Attack','Fast Enemy Attack','Tank Enemy Attack','Ranged Enemy Attack',None,'Boss Attack',
             'Vampire Enemy Attack','Ray Enemy Attack','Scatter Enemy Attack',None,None,'Overcharge Enemy Attack')
ELS_SOURCE='Tower Hub enemy-level-skip, checked 2026-12-07; Rend 1.8.4 catalog; fixed point carry is declared model'
TABLE_SOURCE='kb/enemies/tables/enemy-{health,damage}-table.csv; retained sparse legacy anchors, not current-game verification'
ENEMY_SOURCE='Tower Hub enemies and Tower Central HQ enemy health ratios, checked 2026-12-07; source-specific type labs; conditional model'


def _any(a):
    return bool(np.any(a)) if isinstance(a,np.ndarray) else bool(a)


def _scalar_or_array(a):
    return a if isinstance(a,np.ndarray) and a.ndim else float(a)


def _ints(a,lo,hi,name):
    if isinstance(a,(int,float,np.integer,np.floating)) and not isinstance(a,(bool,np.bool_)):
        if not math.isfinite(a) or a<lo or a>hi or a!=math.floor(a):
            raise ValueError(f'invalid {name}')
        return int(a)
    a=np.asarray(a)
    if a.dtype.kind not in 'iuf' or not np.all(np.isfinite(a)) or np.any(a<lo) or np.any(a>hi) or np.any(a!=np.floor(a)):
        raise ValueError(f'invalid {name}')
    return a.astype(np.int64)


def _rates(pct):
    if isinstance(pct,(int,float,np.integer,np.floating)):
        if not math.isfinite(pct) or pct<0 or pct>100:
            raise ValueError('invalid level skip percentage')
        return round(float(pct)*(SKIP_SCALE/100))
    a=np.asarray(pct,dtype=float)
    if not np.all(np.isfinite(a)) or np.any(a<0) or np.any(a>100):
        raise ValueError('invalid level skip percentage')
    return np.rint(a*(SKIP_SCALE/100)).astype(np.int64)


def skip_transition(steps,rate_pct,carry_ticks):
    """Return (enemy levels gained, next carry) for one constant-rate segment."""
    n=_ints(steps,0,MAX_WAVE,'wave steps')
    c=_ints(carry_ticks,0,SKIP_SCALE-1,'carry ticks')
    total=c+n*_rates(rate_pct)
    return _scalar_or_array(n-total//SKIP_SCALE),_scalar_or_array(total%SKIP_SCALE)


@dataclass(frozen=True)
class WaveState:
    display: int
    attack: int
    health: int
    attack_carry: int=0
    health_carry: int=0

    def __post_init__(self):
        for value in (self.display,self.attack,self.health):
            _ints(value,1,MAX_WAVE,'wave state')
        if self.attack>self.display or self.health>self.display:raise ValueError('enemy wave ahead of display wave')
        for c in (self.attack_carry,self.health_carry):_ints(c,0,SKIP_SCALE-1,'carry')

    def advance(self,steps,attack_pct,health_pct):
        if np.ndim(steps) or np.ndim(attack_pct) or np.ndim(health_pct):raise ValueError('scalar wave segment required')
        a,ac=skip_transition(steps,attack_pct,self.attack_carry)
        h,hc=skip_transition(steps,health_pct,self.health_carry)
        return WaveState(self.display+int(steps),self.attack+int(a),self.health+int(h),int(ac),int(hc))


def progress_schedule(start,segments):
    """Explicit successive segments (number of display advances, EALS pp, EHLS pp).

    No rate is retroactively applied to earlier waves. Skipped display waves are
    included in advances; time and kill events are separate.
    """
    out=[start]
    for count,a,h in segments:out.append(out[-1].advance(count,a,h))
    return tuple(out)


def free_upgrade_rolls(rates_pp,opportunities,*,seed):
    """Independent per-category floor + Bernoulli rolls (including >100% rates).

    rates_pp shape (3,) or (opportunities,3), columns attack/defense/utility.
    Caller supplies the processed-wave opportunities including skipped waves.
    This returns triggers, not allocated levels or simulated kills.
    """
    n=int(_ints(opportunities,0,MAX_WAVE,'opportunities'))
    a=np.asarray(rates_pp,dtype=float)
    if a.shape not in ((3,),(n,3)) or not np.all(np.isfinite(a)) or np.any(a<0) or np.any(a>10000):
        raise ValueError('invalid free upgrade rates')
    if isinstance(seed,bool) or not isinstance(seed,(int,np.integer)) or seed<0:raise ValueError('nonnegative integer seed required')
    p=np.broadcast_to(a,(n,3))/100
    whole=np.floor(p).astype(np.int64)
    result=whole+(np.random.default_rng(seed).random((n,3))<(p-whole))
    result.setflags(write=False)
    return result


def skipped_wave_reward_factors(count):
    """Per-skipped-wave reward multipliers, not cumulative or actual kill income."""
    n=int(_ints(count,0,1000,'skipped wave count'))
    a=np.power(1.1,np.arange(1,n+1,dtype=float))
    a.setflags(write=False)
    return a


class EnemyCurves:
    """Numeric anchors and explicit interpolation with a per-cell finite guard."""
    def __init__(self,columns,waves,hp,attack):
        self.columns=tuple(columns)
        self.waves=np.asarray(waves,dtype=np.int64)
        self.hp=np.asarray(hp,dtype=float)
        self.attack=np.asarray(attack,dtype=float)
        shape=(len(self.waves),len(self.columns))
        if len(set(self.columns))!=len(self.columns) or len(self.waves)<2 or self.waves[0]!=1 or np.any(np.diff(self.waves)<=0) or self.hp.shape!=shape or self.attack.shape!=shape:
            raise ValueError('invalid curve table shape or wave axis')
        for a in (self.hp,self.attack):
            if np.any(np.isfinite(a)&(a<=0)):raise ValueError('nonpositive enemy anchor')
        for a in (self.waves,self.hp,self.attack):a.setflags(write=False)

    @classmethod
    def load(cls,directory):
        def read(path):
            with Path(path).open(newline='',encoding='utf-8-sig') as f:
                r=csv.reader(f);header=next(r)
                if header[0]!='wave_actual':raise ValueError('unknown enemy table header')
                rows=list(r)
            if any(len(row)!=len(header) for row in rows):raise ValueError('ragged enemy table')
            waves=[int(row[0]) for row in rows]
            def number(s):
                if not s.strip():return float('nan')
                return float(s)
            return header[1:],waves,[[number(s) for s in row[1:]] for row in rows]
        a,w,h=read(Path(directory)/'enemy-health-table.csv')
        b,v,d=read(Path(directory)/'enemy-damage-table.csv')
        if a!=b or w!=v:raise ValueError('enemy tables disagree on axes')
        return cls(a,w,h,d)

    def column_id(self,name):
        if name not in self.columns:raise ValueError(f'unsupported tier/league: {name}')
        return self.columns.index(name)

    def lookup(self,stat,column,wave,interpolate):
        """Mode 0 exact anchor only; mode 1 retained legacy linear interpolation.

        Never cross a nonfinite endpoint; exact finite endpoints remain usable.
        Does not imply that interpolated values are measured or exact.
        """
        if stat not in ('health','attack'):raise ValueError('unknown enemy stat')
        values=self.hp if stat=='health' else self.attack
        t=_ints(column,0,len(self.columns)-1,'enemy column')
        w=_ints(wave,int(self.waves[0]),int(self.waves[-1]),'enemy wave')
        m=_ints(interpolate,0,1,'interpolation policy')
        if isinstance(t,int) and isinstance(w,int) and isinstance(m,int):
            upper=int(self.waves.searchsorted(w,side='left'))
            exact=self.waves[upper]==w
            if not exact and m==0:raise ValueError('wave not a retained table anchor; explicit interpolation required')
            lower=upper if exact else upper-1
            lo,hi=float(values[lower,t]),float(values[upper,t])
            if not math.isfinite(lo) or not math.isfinite(hi):raise ValueError('nonfinite enemy anchor; no extrapolation')
            if exact:return lo
            return lo+(hi-lo)*((w-int(self.waves[lower]))/int(self.waves[upper]-self.waves[lower]))
        t,w,m=np.broadcast_arrays(t,w,m)
        upper=np.searchsorted(self.waves,w,side='left')
        exact=self.waves[upper]==w
        lower=np.where(exact,upper,upper-1)
        if np.any(~exact&(m==0)):raise ValueError('wave not a retained table anchor; explicit interpolation required')
        lo,hi=values[lower,t],values[upper,t]
        if np.any(~np.isfinite(lo)|~np.isfinite(hi)):raise ValueError('nonfinite enemy anchor; no extrapolation')
        gap=np.maximum(self.waves[upper]-self.waves[lower],1)
        fraction=(w-self.waves[lower])/gap
        return _scalar_or_array(lo+(hi-lo)*fraction)


def _product(*a):
    out=1.
    for v in a:out=out*v
    return out


def build_wave_model(catalog,module_tables,enemy_curves):
    parent=build_timing_model(catalog,module_tables)
    inputs,rules=dict(parent.inputs),dict(parent.rules)
    def primitive(name,unit,low=0.,high=np.inf,integer=False):
        inputs[name]=Input(unit,low=low,high=high,integer=integer);return name
    def add(name,deps,fn,unit,source=ELS_SOURCE,status='conditional_model'):
        inputs.pop(name,None);rules[name]=Rule(tuple(deps),fn,unit,source,status);return name
    def neutral_lab(name,zero=0):
        k=lab(name);catalog.tracks[k].bind(inputs,rules,level_zero_effect=zero);return effect(k)
    def vault_pp(key):
        t=catalog.tracks[vault(key)]
        a=np.zeros(t.max_level+1)
        for n in range(1,t.max_level+1):
            s=str(t.rows[n]['effectDisplay'])
            if not s.endswith('%'):raise ValueError('invalid Vault percentage')
            a[n]=float(s[:-1])
        a.setflags(write=False)
        return add(effect(t.id),[level(t.id)],lambda n,a=a: _scalar_or_array(a[np.asarray(n,dtype=np.intp)]),'pp',t.source+'; reviewed display interpretation')
    enable=primitive('els.enabled','bool',high=1,integer=True)
    generic=neutral_lab('Battle Condition Reduction');specific=neutral_lab('Enemy Level Skip Reduction')
    sub=primitive('battle.els_subtract_raw_pp','pp',high=100)
    mult=primitive('battle.els_multiply_reduction_raw_pp','pp',high=100)
    decay=primitive('battle.els_decay_raw_pp','pp',high=MAX_WAVE)
    add('battle.els_research_remaining',[generic,specific],lambda a,b:maximum(0.,1-(a+b)/100),'fraction')
    add('battle.els_subtract_pp',[sub,'battle.els_research_remaining'],_product,'pp')
    add('battle.els_multiply_factor',[mult,'battle.els_research_remaining'],lambda a,b:1-a*b/100,'x')
    add('battle.els_decay_pp',[decay,generic],lambda a,b:a*(1-b/100),'pp')
    for kind in ('Attack','Health'):
        name='els.'+kind.lower()
        k=ws('Utility','Enemy '+kind+' Level Skip');t=catalog.tracks[k]
        # Independently reviewed linear base effect; verify EVERY retained anchor
        # before using it for missing levels. Costs stay sparse.
        if t.max_level!=699 or any(not math.isclose(t.effect(n)*100,.05*(n+1),rel_tol=1e-10,abs_tol=1e-10) for n in t.rows):
            raise ValueError('ELS catalog disagrees with reviewed base rule')
        base=add(name+'.workshop_pp',[level(k)],lambda n:.05*(n+1),'pp',ELS_SOURCE+'; level formula checked against all retained anchors')
        l=neutral_lab('Enemy '+kind+' Level Skip')
        roll='module.generator.effective.Enemy '+kind+' Level Skip'
        relic=primitive(name+'.relic_pp','pp')
        other=primitive(name+'.other_additive_pp','pp',low=-100,high=100)
        v=vault_pp('power.utility.enemy'+kind+'Skip')
        enh=effect(enhancement('Enemy Level Skips +'))
        add(name+'.raw_pct',[base,l,roll,relic,v,other,enh,enable],lambda b,l,r,re,v,o,e,g:g*minimum(100.,maximum(0.,(b+l+r+re+v+o)*e)),'pp')
        add(name+'.effective_pct',[name+'.raw_pct','battle.els_subtract_pp','battle.els_multiply_factor','battle.els_decay_pp',enable],
            lambda p,s,m,d,g:g*maximum(0.,(p-s)*m-d),'pp')
    for name in ('display','attack','health'):
        primitive('wave.start.'+name,'wave',low=1,high=MAX_WAVE,integer=True)
    primitive('wave.target_display','wave',low=1,high=MAX_WAVE,integer=True)
    def steps(start,target,a,h):
        if _any((target<start)|(a>start)|(h>start)):raise ValueError('inconsistent wave state')
        return target-start
    add('wave.steps',['wave.start.display','wave.target_display','wave.start.attack','wave.start.health'],steps,'count')
    for kind in ('attack','health'):
        carry=primitive('wave.start.'+kind+'_carry_ticks','ticks',high=SKIP_SCALE-1,integer=True)
        deps=['wave.steps','els.'+kind+'.effective_pct',carry]
        add('wave.'+kind+'_gained',deps,lambda n,p,c:skip_transition(n,p,c)[0],'count')
        add('wave.'+kind+'_carry_ticks',deps,lambda n,p,c:skip_transition(n,p,c)[1],'ticks')
        add('wave.'+kind,['wave.start.'+kind,'wave.'+kind+'_gained'],lambda a,b:a+b,'wave')
    curve_source=getattr(enemy_curves,'source',TABLE_SOURCE)
    curve_status=getattr(enemy_curves,'status','historical_anchor_or_explicit_interpolation')
    col=primitive('enemy.column_id','id',high=len(enemy_curves.columns)-1,integer=True)
    mode=primitive('enemy.interpolate','bool',high=1,integer=True)
    add('enemy.base_health',[col,'wave.health',mode],lambda c,w,m:enemy_curves.lookup('health',c,w,m),'hp',curve_source,curve_status)
    add('enemy.base_attack',[col,'wave.attack',mode],lambda c,w,m:enemy_curves.lookup('attack',c,w,m),'damage',curve_source,curve_status)
    # Smite's wave-level source is explicitly separate from target maximum HP.
    add('enemy.wave_hp',['enemy.base_health'],lambda h:h,'hp',curve_source+'; base wave HP interpretation','conditional_model')
    typ=primitive('enemy.type_id','id',high=len(TYPES)-1,integer=True)
    def select(i,*values):
        # Stack only broadcasted operands, preserving scalar/batch parity.
        if not any(isinstance(v,np.ndarray) for v in (i,*values)):return values[int(i)]
        arrays=np.broadcast_arrays(i,*values)
        return np.take_along_axis(np.stack(arrays[1:]),arrays[0].astype(np.intp)[None,...],axis=0)[0]
    add('enemy.type_health_factor',[typ],lambda i:_scalar_or_array(HEALTH_FACTORS[np.asarray(i,dtype=np.intp)]),'x',ENEMY_SOURCE)
    hp_labs=[neutral_lab(n) for n in HEALTH_LABS]
    zero=add('enemy.no_lab_pp',(),lambda:0.,'pp')
    attack_labs=[neutral_lab(n) if n else zero for n in ATTACK_LABS]
    add('enemy.health_lab_pp',[typ,*hp_labs],select,'pp',ENEMY_SOURCE)
    add('enemy.attack_lab_pp',[typ,*attack_labs],select,'pp',ENEMY_SOURCE)
    add('enemy.boss_health_factor',[typ,'perk.total.boss_specific_health_factor'],lambda t,b:where(t==TYPES.index('Boss'),b,1.),'x',ENEMY_SOURCE)
    health_other=primitive('enemy.health_other_factor','x')
    add('enemy.max_health',['enemy.base_health','enemy.type_health_factor','enemy.health_lab_pp','perk.trade.enemy_health_factor','enemy.boss_health_factor',health_other],
        lambda b,t,l,p,boss,o:b*t*(1+l/100)*p*boss*o,'hp',ENEMY_SOURCE+'; other factor includes explicit vault/conditions/fleet state')
    # A base wave attack number is NOT necessarily the attack of a given enemy.
    # Explicit attack type factor and scenario factor; special attacks use separate rules.
    attack_type=primitive('enemy.attack_type_factor','x')
    attack_other=primitive('enemy.attack_other_factor','x')
    add('enemy.nominal_attack',['enemy.base_attack','enemy.attack_lab_pp','perk.total.enemy_damage_factor',typ,'perk.trade.ranged_damage_penalty',attack_type,attack_other],
        lambda b,l,p,t,r,a,o:b*(1+l/100)*p*where(t==TYPES.index('Ranged'),r,1.)*a*o,'damage',ENEMY_SOURCE+'; excludes special drain/projectile rules')
    e=Engine(inputs,rules);e.catalog_version=catalog.version;e.game_version=catalog.game_version
    return e
