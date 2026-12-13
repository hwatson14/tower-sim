"""Run-perk arithmetic layered on the compiled model.

Values are per-pick Rend 1.8.4 data; formulas use dated community references.
A selected perk is not a permanent upgrade, and mode gating is explicit.
"""
import numpy as np
from .compiled_engine import Engine, Input, Rule
from .compiled_catalog import TrackId
from .compiled_level_model import level, lab, uw, effect
from .compiled_modules import build_module_model
from .compiled_mechanics import where

SOURCE = 'Rend 1.8.4 per-pick rows; TowerLoop v29.1.3 and Tower Hub perk rules, reviewed 2026-12-07'


def perk(key):
    return TrackId('perk',str(key))


def _any(value):
    return bool(np.any(value)) if isinstance(value,np.ndarray) else bool(value)


def _product(*args):
    result=1.
    for x in args:result=result*x
    return result


def build_run_model(catalog,tables):
    """All 34 indexed perk selections expose numeric effect nodes.

    Only reviewed consumers are wired; other effects are explicit outputs.
    The existing caller-supplied runtime factors must EXCLUDE these perks.
    """
    parent=build_module_model(catalog,tables)
    inputs,rules=dict(parent.inputs),dict(parent.rules)
    def add(name,deps,fn,unit,source=SOURCE,status='community_model_unverified'):
        inputs.pop(name,None)
        rules[name]=Rule(tuple(deps),fn,unit,source,status)
        return name
    def primitive(name,unit='bool',low=0.,high=1.,integer=True):
        inputs[name]=Input(unit,low=low,high=high,integer=integer)
        return name
    def neutral_lab(name,zero):
        k=lab(name)
        catalog.tracks[k].bind(inputs,rules,level_zero_effect=zero)
        return effect(k)
    enabled=primitive('run.perks_allowed')
    unlock=level(lab('Unlock Perks'))
    spb=neutral_lab('Standard Perks Bonus',0)
    tob=neutral_lab('Improve Trade-off Perks',0)
    uw_names={20:'sm',21:'ps',22:'dw',23:'ilm',24:'gt',25:'cl',26:'cf',27:'bh',28:'sl'}
    vals={}
    for k in list(range(15))+list(range(20,29))+list(range(40,50)):
        track=catalog.tracks[perk(k)]
        values=[track.effect(i) for i in range(1,track.max_level+1)]
        if not values or any(v!=values[0] for v in values):
            raise ValueError(f'perk {k} is not a constant per-pick effect')
        vals[k]=values[0]
        deps=[level(perk(k)),enabled,unlock]
        if k in uw_names:
            deps.append(primitive('run.uw.'+uw_names[k]+'.available'))
        def picks(n,allow,unlocked,available=1):
            active=n*allow
            if _any((active>0)&((unlocked==0)|(available==0))):
                raise ValueError('selected perk unavailable in this run')
            return active
        add(f'perk.{k}.picks',deps,picks,'count')
    def node(key,name,kind,*,value=None,scaling=1.):
        b=vals[key] if value is None else value
        p=f'perk.{key}.picks'
        if kind=='standard_multiplier':
            deps=[p,spb];fn=lambda n,s:where(n>0,(1+(b-1)*n)*(1+s/100),1.)
        elif kind=='standard_add':
            deps=[p,spb];fn=lambda n,s:b*n*(1+s/100)
        elif kind=='standard_remaining':
            deps=[p,spb];fn=lambda n,s:1-b*n*(1+s/100)/100
        elif kind=='trade_multiplier':
            deps=[p,tob];fn=lambda n,s:where(n>0,b*(1+s*scaling/100),1.)
        elif kind=='trade_remaining':
            deps=[p,tob];fn=lambda n,s:where(n>0,1-b*(1+s*scaling/100)/100,1.)
        elif kind=='fixed_multiplier':
            deps=[p];fn=lambda n:where(n>0,b,1.)
        elif kind=='fixed_add':
            deps=[p];fn=lambda n:b*n
        else:
            raise ValueError(kind)
        if 'multiplier' in kind or 'remaining' in kind:unit='x'
        elif name.endswith('_pp'):unit='pp'
        elif name.endswith('_duration_add'):unit='s'
        elif name.endswith('_reduction_m'):unit='m'
        elif name.endswith('game_speed_add'):unit='speed'
        else:unit='count'
        return add(name,deps,fn,unit)
    # Separate outputs preserve stage/target semantics and trade-off downsides.
    for k,name in [(0,'health'),(1,'damage'),(2,'regen'),(3,'coins'),(5,'interest'),(6,'mine_damage'),(13,'cash'),(14,'absolute_defense')]:
        node(k,f'perk.standard.{name}_factor','standard_multiplier')
    for k,name in [(8,'free_upgrade_pp'),(9,'defense_pp'),(12,'game_speed_add')]:
        node(k,'perk.standard.'+name,'standard_add')
    node(10,'perk.standard.wave_requirement_fraction','standard_remaining')
    for k,name in [(4,'bounce_targets'),(7,'orbs'),(11,'random_uw_grant')]:
        node(k,'perk.standard.'+name,'fixed_add')
    for k,name in [(21,'swamp_radius_factor'),(24,'gt_bonus_factor'),(25,'cl_damage_factor'),(28,'sl_damage_factor')]:
        node(k,'perk.uw.'+name,'fixed_multiplier')
    for k,name in [(20,'sm_extra_missiles'),(22,'dw_extra_waves'),(23,'ilm_catalog_mine_value'),(26,'cf_duration_add'),(27,'bh_duration_add')]:
        node(k,'perk.uw.'+name,'fixed_add')
    # The raw catalog value is not proof of the count in every extra set.
    node(23,'perk.uw.ilm_extra_sets','fixed_add',value=1.)
    for k,name in [(40,'damage_factor'),(41,'coin_factor'),(46,'cash_wave_factor'),(47,'regen_factor'),(49,'lifesteal_factor')]:
        node(k,'perk.trade.'+name,'trade_multiplier')
    for k,name in [(42,'enemy_health_factor'),(43,'enemy_damage_factor'),(45,'enemy_speed_factor'),(48,'boss_health_factor')]:
        node(k,'perk.trade.'+name,'trade_remaining',scaling=.5 if k==48 else 1.)
    node(44,'perk.trade.ranged_attack_distance_reduction_m','fixed_add')
    # Penalties from the current Rend printed names and community descriptions.
    # They do not improve with trade-off research.
    for k,name,b in [(40,'boss_health_penalty',8.),(41,'health_coin_penalty',.3),(42,'regen_penalty',.1),(42,'lifesteal_penalty',.1),
                     (43,'damage_penalty',.5),(44,'ranged_damage_penalty',3.),(45,'enemy_damage_penalty',2.5),
                     (46,'kill_cash_factor',0.),(47,'health_regen_penalty',.4),(48,'boss_speed_penalty',1.5),(49,'knockback_penalty',.3)]:
        node(k,'perk.trade.'+name,'fixed_multiplier',value=b)
    for target,deps in {
        'health_factor':['perk.standard.health_factor','perk.trade.health_coin_penalty','perk.trade.health_regen_penalty'],
        'damage_factor':['perk.standard.damage_factor','perk.trade.damage_factor','perk.trade.damage_penalty'],
        'regen_factor':['perk.standard.regen_factor','perk.trade.regen_factor','perk.trade.regen_penalty'],
        'coins_factor':['perk.standard.coins_factor','perk.trade.coin_factor'],
        'enemy_damage_factor':['perk.trade.enemy_damage_factor','perk.trade.enemy_damage_penalty'],
        'boss_specific_health_factor':['perk.trade.boss_health_factor','perk.trade.boss_health_penalty'],
        'lifesteal_factor':['perk.trade.lifesteal_factor','perk.trade.lifesteal_penalty'],
    }.items():add('perk.total.'+target,deps,_product,'x')
    keys=list(range(15))+list(range(20,29))+list(range(40,50))
    add('perk.selected_count',[f'perk.{k}.picks' for k in keys],lambda *a:sum(a),'count')
    add('perk.interval_base_waves',['perk.selected_count'],lambda n:where(n>=40,350,where(n>=30,300,where(n>=20,250,200))),'waves')
    def interval(base,wr,n,spb_pp,allowed,unlocked):
        # Use integer-valued rational arithmetic before the floor to avoid
        # binary floating round-off at exact wave breakpoints.
        return where((allowed>0)&(unlocked>0),((base-wr)*(10000-20*n*(100+spb_pp)))//10000,0.)
    add('perk.current_bracket_interval_waves',['perk.interval_base_waves',level(lab('Waves Required')),'perk.10.picks',spb,enabled,unlock],
        interval,'waves',SOURCE+'; current bracket only, not a complete offer timeline')
    def wrap(name,modifier,operation):
        old=rules[name];base='preperk.'+name
        rules[base]=old
        fn=(lambda a,b:a*b) if operation=='multiply' else (lambda a,b:a+b)
        add(name,[base,modifier],fn,old.unit)
    for target,p in [('tower.hp','health_factor'),('tower.damage','damage_factor'),('tower.regen','regen_factor')]:
        wrap(target,'perk.total.'+p,'multiply')
    wrap('tower.defense_raw_pct','perk.standard.defense_pp','add')
    # Stage is inherited from existing free-upgrade composition. The exact
    # in-game ordering against Workshop+ and relics still needs a matched panel.
    for category in ('attack','defense','utility'):
        target=f'free_upgrade.{category}_pct.runtime_additive_pp'
        other=primitive(target+'.excluding_perks','pp',low=-np.inf,high=np.inf,integer=False)
        add(target,[other,'perk.standard.free_upgrade_pp'],lambda x,p:x+p,'pp',status='legacy_staging_unverified')
    # Explicit economy output; do not multiply a global coin perk twice.
    add('economy.coins_per_kill_with_perks',['economy.coins_per_kill_base','perk.total.coins_factor'],_product,'x',
        SOURCE+'; excludes spatial/kill-conditioned UW multipliers')
    wrap('cl.multiplier','perk.uw.cl_damage_factor','multiply')
    wrap('sl.multiplier','perk.uw.sl_damage_factor','multiply')
    wrap('cf.duration','perk.uw.cf_duration_add','add')
    wrap('bh.duration','perk.uw.bh_duration_add','add')
    # GT lab research belongs before the perk; module bonus is outside it.
    gt_bonus_lab=neutral_lab('Golden Tower Bonus',0)
    gt_duration_lab=neutral_lab('Golden Tower Duration',0)
    bh_coin_lab=neutral_lab('Blackhole Coin Bonus',1)
    add('gt.multiplier',[effect(uw('Golden Tower','Bonus')),gt_bonus_lab,'gt.multiplier.other_additive',
                         'perk.uw.gt_bonus_factor','module.core.effective.Golden Tower - Bonus','gt.multiplier.resolved_factor'],
        lambda b,l,o,p,m,f:Input('x').validate(((b+l+o)*p+m)*f),'x',
        SOURCE+'; GT module bonus outside perk; caller other additive excludes research/roll')
    add('gt.duration',[effect(uw('Golden Tower','Duration')),gt_duration_lab,'gt.duration.resolved_additive'],
        lambda b,l,o:Input('s').validate(b+l+o),'s',SOURCE+'; GT duration lab additive')
    # This is researched coin bonus for a qualifying kill, not time-averaged CPH.
    other=primitive('bh.coin.other_factor','x',low=0.,high=np.inf,integer=False)
    add('bh.multiplier',[bh_coin_lab,other],_product,'x',SOURCE+'; BH qualifying kill research bonus')
    e=Engine(inputs,rules);e.catalog_version=catalog.version;e.game_version=catalog.game_version
    return e
