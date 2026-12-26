"""Composed combat primitives and explicit isolated contact traces.

Not a full combat simulator: spatial arrivals, death saves, target selection,
wall rebuild transitions and special enemy attack scheduling remain separate.
"""
from dataclasses import dataclass
import math
import re
import numpy as np

from .compiled_engine import Engine, Input, Rule
from .compiled_composition import ws, enhancement, vault, card
from .compiled_level_model import level, effect, lab
from .compiled_wave import build_wave_model, TYPES
from .compiled_mechanics import maximum, minimum, where

SOURCE='Rend 1.8.4; Tower Hub/TowerLoop damage, wall, package and thorns references checked 2026-12-07'
FLEETS=tuple(TYPES.index(n) for n in ('Saboteur','Commander','Overcharge'))
ELITES=tuple(TYPES.index(n) for n in ('Vampire','Ray','Scatter'))


def _any(x):
    return bool(np.any(x)) if isinstance(x,np.ndarray) else bool(x)


def _finite(x,name,lo=0.,hi=math.inf):
    if isinstance(x,(int,float,np.integer,np.floating)) and not isinstance(x,(bool,np.bool_)):
        value=float(x)
        if not math.isfinite(value) or value<lo or value>hi:
            raise ValueError(f'invalid {name}')
        return value
    a=np.asarray(x)
    if a.dtype.kind not in 'iuf' or not np.all(np.isfinite(a)) or np.any(a<lo) or np.any(a>hi):
        raise ValueError(f'invalid {name}')
    return float(a) if a.ndim==0 else a


def _product(*values):
    out=1.
    for v in values:out=out*v
    return out


def _in(value,choices):
    result=value==choices[0]
    for c in choices[1:]:result=result|(value==c)
    return result


def incoming_damage(raw,defense_pct,absolute,pre_remaining=1.,post_remaining=1.):
    """Declared damage order: pre-reductions, defense %, absolute, post-reductions."""
    a=_finite(raw,'raw damage');p=_finite(defense_pct,'defense percent',0,100)
    b=_finite(absolute,'absolute defense');pre=_finite(pre_remaining,'pre-defense remaining',0,1)
    post=_finite(post_remaining,'post-defense remaining',0,1)
    return maximum(0.,a*pre*(1-p/100)-b)*post


def heal_capped(current,cap,gain):
    """A heal cannot damage an already-overhealed defender or resurrect a dead one."""
    h=_finite(current,'current HP');c=_finite(cap,'heal ceiling');g=_finite(gain,'heal amount')
    return where(h>0,h+minimum(maximum(0.,c-h),g),0.)


def thorns_damage(target_current,target_max,thorns_pct,type_id,remaining=1.,sharp_hits=0.,sharp_enabled=0.):
    current=_finite(target_current,'target current HP');cap=_finite(target_max,'target max HP')
    if _any(current>cap):raise ValueError('target health exceeds supplied maximum')
    p=_finite(thorns_pct,'thorns pp');r=_finite(remaining,'thorns remaining',0,1)
    n=_finite(sharp_hits,'prior wall hits');g=_finite(sharp_enabled,'Sharp Fortitude gate',0,1)
    fleet=_in(type_id,FLEETS);boss=type_id==TYPES.index('Boss')
    basis=where(fleet,current,cap)
    scale=where(fleet,.15,where(boss,.5,1.))
    # Current reference: +1% per subsequent Wall Thorn hit. Exact interaction
    # with other thorns modifiers is a declared linear amplifier model.
    return minimum(current,basis*p/100*scale*r*(1+.01*n*g))


@dataclass(frozen=True)
class Contact:
    time: float
    incoming: float
    thorn_fraction: float
    thorn_current_basis: bool=False

    def __post_init__(self):
        for name,value in [('time',self.time),('incoming',self.incoming),('thorn_fraction',self.thorn_fraction)]:
            if not isinstance(value,(int,float,np.integer,np.floating)) or isinstance(value,(bool,np.bool_)):raise ValueError(f'scalar {name} required')
            _finite(value,name)
        if not isinstance(self.thorn_current_basis,bool):raise ValueError('explicit thorn basis required')


@dataclass(frozen=True)
class ContactResult:
    outcome: str
    time: float
    defender_hp: float
    target_hp: float
    contacts: int
    received_damage: float
    restored_hp: float


def contact_trace(*,defender_hp,regen_cap,regen_per_s,target_hp,target_max_hp,
                  target_dps,contacts,horizon,thorn_on_lethal):
    """One isolated defender/target trace, exact for explicit hit order and inputs.

    Passive target DPS and defender regen operate between supplied contacts.
    At a contact, incoming damage precedes retaliation. Caller selects whether
    a lethal hit still triggers retaliation. Stop at first death; no rebuild,
    carryover, healing from death, spatial or death-save inference.
    """
    h,c,r,t,m,d,end=(_finite(v,n) for n,v in [
        ('defender hp',defender_hp),('regen cap',regen_cap),('regen rate',regen_per_s),
        ('target hp',target_hp),('target max',target_max_hp),('target dps',target_dps),('horizon',horizon)])
    if any(np.ndim(x) for x in (h,c,r,t,m,d,end)) or t>m or not isinstance(thorn_on_lethal,bool):
        raise ValueError('invalid scalar trace state or tie policy')
    events=tuple(contacts)
    if len(events)>100_000 or any(not isinstance(x,Contact) for x in events) or any(a.time>b.time for a,b in zip(events,events[1:])):
        raise ValueError('invalid ordered contact trace')
    now=0.;hits=0;received=0.;restored=0.
    def finish():
        outcome='mutual' if h<=0 and t<=0 else 'defender_destroyed' if h<=0 else 'target_killed' if t<=0 else 'horizon'
        return ContactResult(outcome,now,max(0.,h),max(0.,t),hits,received,restored)
    if h==0 or t==0:return finish()
    def advance(until):
        nonlocal now,h,t,restored
        elapsed=until-now
        if d>0 and t/d<=elapsed:
            elapsed=t/d;dead=True
        else:dead=False
        gain=min(max(0.,c-h),r*elapsed);restored+=gain;h+=gain
        t=0. if dead else max(0.,t-d*elapsed)
        now+=elapsed
    for event in events:
        if event.time>=end:break  # half-open horizon
        advance(event.time)
        if t<=0:return finish()
        hits+=1;received+=event.incoming;h=max(0.,h-event.incoming)
        if h>0 or thorn_on_lethal:
            thorn=(t if event.thorn_current_basis else m)*event.thorn_fraction
            t=max(0.,t-thorn)
        if h<=0 or t<=0:return finish()
    advance(end)
    return finish()


def build_combat_model(catalog,module_tables,enemy_curves):
    parent=build_wave_model(catalog,module_tables,enemy_curves)
    inputs,rules=dict(parent.inputs),dict(parent.rules)
    def primitive(name,unit,low=0.,high=np.inf,integer=False):
        inputs[name]=Input(unit,low=low,high=high,integer=integer);return name
    def add(name,deps,fn,unit,source=SOURCE,status='conditional_model'):
        inputs.pop(name,None);rules[name]=Rule(tuple(deps),fn,unit,source,status);return name
    def neutral_lab(name,zero):
        k=lab(name);catalog.tracks[k].bind(inputs,rules,level_zero_effect=zero);return effect(k)
    def display(k,suffix,zero,unit):
        t=catalog.tracks[k];a=np.full(t.max_level+1,np.nan);a[0]=zero
        pattern=re.compile(r'\+?([0-9]+(?:\.[0-9]+)?)'+re.escape(suffix))
        for n,row in t.rows.items():
            if n==0:continue
            m=pattern.fullmatch(str(row.get('effectDisplay','')).strip())
            if m:a[n]=float(m.group(1))
        a.setflags(write=False)
        return add(effect(k),[level(k)],lambda n,a=a:a[np.asarray(n,dtype=np.intp)],unit,t.source+'; typed display interpretation')
    def equipped_card(name,suffix,neutral,unit):
        k=card(name);base=display(k,suffix,neutral,unit)
        gate=primitive('card.'+name+'.equipped','bool',high=1,integer=True)
        def active(b,n,g):
            if _any((g>0)&(n==0)):raise ValueError('equipped card has level zero')
            return where(g>0,b,neutral)
        return add('card.'+name+'.effective',[base,level(k),gate],active,unit)
    fortress=equipped_card('Fortress','x',1.,'x')
    abs_lab=neutral_lab('Defense Absolute',1.)
    v=display(vault('power.defense.defenseAbsolute'),'%',0.,'pp')
    relic=primitive('tower.defense_absolute.relic_bonus_pp','pp')
    extra=primitive('tower.defense_absolute.other_factor','x')
    add('tower.defense_absolute',[effect(ws('Defense','Defense Absolute')),abs_lab,fortress,
        effect(enhancement('Defense Absolute +')),'module.armor.effective.Defense Absolute',v,relic,extra,'perk.standard.absolute_defense_factor'],
        lambda b,l,c,e,m,v,r,o,p:b*l*c*e*(1+m/100)*(1+v/100)*(1+r/100)*o*p,'damage')
    # Package chance/amount/cap are three distinct quantities. Research adds
    # percentage points or 0.01x, not a multiplication of the final amount.
    pkg_gate=primitive('package.enabled','bool',high=1,integer=True)
    pc=equipped_card('Recovery Package Chance','%',0.,'pp')
    chance_lab=neutral_lab('Recovery Package Chance',0.)
    chance_other=primitive('package.chance_other_pp','pp',low=-100,high=100)
    add('package.chance_raw_pct',[effect(ws('Utility','Recovery Package Chance')),chance_lab,pc,
        'module.generator.effective.Package Chance',chance_other,pkg_gate],lambda b,l,c,m,o,g:g*maximum(0.,100*b+l+c+m+o),'pp')
    add('package.chance_pct',['package.chance_raw_pct'],lambda p:minimum(100.,p),'pp')
    add('package.after_boss',[level(lab('Package After Boss')),pkg_gate],_product,'bool')
    amount_lab=neutral_lab('Recovery Package Amount',0.);max_lab=neutral_lab('Recovery Package Max',0.)
    amount_v=display(vault('power.utility.recoveryAmount'),'%',0.,'pp')
    max_v=display(vault('power.utility.maxRecovery'),'%',0.,'pp')
    amount_relic=primitive('package.amount_relic_pp','pp')
    amount_other=primitive('package.amount_other_factor','x')
    max_other=primitive('package.max_other_factor','x')
    recovery_enh=effect(enhancement('Recovery Package +'))
    add('package.amount_fraction',[effect(ws('Utility','Recovery Amount')),amount_lab,'module.generator.effective.Recovery Amount',
        amount_v,amount_relic,amount_other,recovery_enh,pkg_gate],
        lambda b,l,m,v,r,o,e,g:g*(b+(l+m)/100)*(1+v/100)*(1+r/100)*o*e,'fraction')
    add('package.max_multiplier',[effect(ws('Utility','Max Recovery')),max_lab,'module.generator.effective.Max Recovery',
        max_v,max_other,recovery_enh,pkg_gate],
        lambda b,l,m,v,o,e,g:where(g>0,(b+l/100+m)*(1+v/100)*o*e,1.),'x')
    add('package.heal_amount',['tower.hp','package.amount_fraction'],_product,'hp')
    add('package.hp_ceiling',['tower.hp','package.max_multiplier'],_product,'hp')
    current=primitive('combat.defender_current_hp','hp')
    add('combat.tower_hp_after_package',[current,'package.hp_ceiling','package.heal_amount'],heal_capped,'hp')
    # The wall fortification value is a capacity, not automatically filled HP.
    add('combat.wall_regen_ceiling',['wall.hp_final'],lambda v:v,'hp')
    elapsed=primitive('combat.regen_elapsed_s','s')
    add('combat.wall_hp_after_regen',[current,'combat.wall_regen_ceiling','wall.regen',elapsed],lambda h,c,r,t:heal_capped(h,c,r*t),'hp')
    # Explicit pre/post reduction placement prevents assuming a single order for
    # every unique DR mechanic. CF remaining fraction is independently exposed.
    heat=primitive('combat.heat_up_applies','bool',high=1,integer=True)
    hits=primitive('combat.prior_enemy_hits','count',high=10000,integer=True)
    add('combat.heat_multiplier',[heat,hits],lambda g,n:where(g>0,1.04**n,1.),'x',
        SOURCE+'; multiplicative melee heat-up, not legacy linear boss rule')
    add('combat.raw_hit',['enemy.nominal_attack','combat.heat_multiplier'],_product,'damage')
    pre=primitive('combat.pre_defense_remaining','fraction',high=1)
    post=primitive('combat.post_defense_remaining','fraction',high=1)
    cf_on=primitive('combat.cf_active_at_hit','bool',high=1,integer=True)
    add('combat.cf_remaining',['cf.dr_pct',cf_on],lambda p,g:1-g*p/100,'fraction')
    add('combat.hit_damage',['combat.raw_hit','tower.defense_pct','tower.defense_absolute',pre,post],incoming_damage,'damage')
    th_wall=primitive('combat.thorns_on_wall','bool',high=1,integer=True)
    prior_wall=primitive('combat.prior_wall_thorn_hits','count',high=10000,integer=True)
    target=primitive('combat.target_current_hp','hp')
    remain=primitive('combat.thorns_remaining','fraction',high=1)
    add('combat.thorns_pp',['tower.thorns_pct','wall.thorns_pct',th_wall],lambda t,w,g:where(g>0,w,t),'pp')
    add('combat.thorns_damage',[target,'enemy.max_health','combat.thorns_pp','enemy.type_id',remain,prior_wall,
        'module.armor.unique.Sharp Fortitude.enabled',th_wall],
        lambda h,m,p,t,r,n,s,w:thorns_damage(h,m,p,t,r,n,s*w),'damage')
    # Plasma Cannon damage is based on enemy max HP, never tower damage.
    plasma=equipped_card('Plasma Cannon','%',0.,'pp')
    mastery=neutral_lab('Plasma Cannon Mastery',5.)
    unlock=level(card('Plasma Cannon','masteryUnlock'))
    add('combat.plasma_pct',[plasma,mastery,unlock,'enemy.type_id'],
        lambda p,m,u,t:where(t==TYPES.index('Boss'),p,where(_in(t,ELITES),p*m*u/100,0.)),'pp')
    plasma_remaining=primitive('combat.plasma_remaining','fraction',high=1)
    add('combat.plasma_damage',['enemy.max_health','combat.plasma_pct',plasma_remaining],lambda h,p,r:h*p/100*r,'damage')
    beams=primitive('combat.vampire_beams','count',high=100,integer=True)
    drain_factor=primitive('combat.vampire_drain_rate_factor','x')
    add('combat.vampire_drain_per_s',['tower.hp',beams,drain_factor],lambda h,n,f:.02*h*n*f,'hp/s',
        SOURCE+'; bypasses ordinary defense/wall; explicit beam count and scenario rate factor')
    add('combat.tower_regen_available',['tower.regen',beams],lambda r,n:where(n>0,0.,r),'hp/s')
    add('combat.wall_regen_available',['wall.regen'],lambda r:r,'hp/s')
    e=Engine(inputs,rules);e.catalog_version=catalog.version;e.game_version=catalog.game_version
    return e
