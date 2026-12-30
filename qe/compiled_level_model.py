"""Level-driven extension of the experimental engine; no report or game I/O.

Raw catalog effects are separate from explicitly supplied composition modifiers.
Target-conditioned effects require target state rather than global assumptions.
"""
import numpy as np
from .compiled_engine import Engine, Input, Rule
from .compiled_catalog import TrackId
from .compiled_mechanics import INPUTS, RULES, chrono_field_slow_cap, maximum, minimum, where


def lab(name):
    return TrackId('lab', name)


def uw(name, track):
    return TrackId('ultimateWeapon', name, track)


def effect(key):
    return key.prefix + '/base_effect'


def level(key):
    return key.prefix + '/level'


# Explicit level-zero semantics for this slice only (absence of completed research).
# Shock has a documented initial effect when its separate unlock is active.
ZERO_EFFECTS = {lab('Wall Regen'):0, lab('Wall Thorns'):0, lab('Wall Fortification'):0,
                lab('Chrono Field Duration'):0, lab('Chrono Field Reduction %'):0,
                lab('Shock Chance'):2.5, lab('Shock Multiplier'):1.1,
                lab('Chain Thunder'):0, lab('Lab Speed'):1, lab('Labs Coin Discount'):0}


def checked(value, spec):
    return spec.validate(value)


def build_level_model(catalog):
    inputs, rules = dict(INPUTS), dict(RULES)
    for track in catalog.tracks.values():
        track.bind(inputs, rules, level_zero_effect=ZERO_EFFECTS.get(track.id))

    def add(name, deps, fn, unit, source, status='conditional_model'):
        inputs.pop(name, None)
        rules[name] = Rule(tuple(deps), fn, unit, source, status)

    def catalog_effect(key, unit):
        track = catalog.tracks[key]
        # Plain numeric displays have no declared unit. Explicit mappings here
        # supply semantics only for specifically reviewed tracks.
        if track.effect_basis != 'base':
            raise ValueError(f'non-base catalog effect for {key}')
        if track.effect_unit not in (unit, 'catalog_raw'):
            raise ValueError(f'unexpected catalog unit for {key}: {track.effect_unit}')
        return effect(key)

    def replace_with_delta(name, key, unit, *, extra=(), factor=False):
        spec = inputs[name]
        base = catalog_effect(key, unit)
        delta = name + '.resolved_additive'
        inputs[delta] = Input(unit, low=-np.inf)
        deps = (base, *extra, delta)
        if factor:
            mul = name + '.resolved_factor'
            inputs[mul] = Input('x')
            deps += (mul,)
            fn = lambda *a: checked(sum(a[:-1])*a[-1], spec)
        else:
            fn = lambda *a: checked(sum(a), spec)
        add(name, deps, fn, unit, 'catalog base plus explicitly supplied resolved modifiers; composition is caller-conditioned')

    # Wall lab effects: port the existing wall formula without assuming missing modules.
    replace_with_delta('wall.regen_pct', lab('Wall Regen'), 'pp')
    add('wall.fortification', [catalog_effect(lab('Wall Fortification'),'pp')], lambda p: 1+p/100,
        'x','qe/query_derived_composites.py:wall_health_fort_factor; Rend Wall Fortification lab', 'legacy_port_unverified')
    add('wall.thorns_level', [catalog_effect(lab('Wall Thorns'),'pp')], lambda p: p,
        'pp','Rend Wall Thorns ratio (legacy primitive name retained)', 'catalog_base_unverified')

    # Catalog levels directly drive the base weapon stats. Effective additions
    # (e.g. module substats, relics, other labs, perks) must be provided explicitly.
    for name,key,unit,factor in [
        ('cl.multiplier',uw('Chain Lightning','Damage'),'x',True),
        ('cl.quantity',uw('Chain Lightning','Quantity'),'count',False),
        ('cl.chance_pct',uw('Chain Lightning','Chance %'),'pp',False),
        ('cf.period',uw('Chrono Field','Cooldown'),'s',False),
        ('gt.duration',uw('Golden Tower','Duration'),'s',False),
        ('gt.period',uw('Golden Tower','Cooldown'),'s',False),
        ('gt.multiplier',uw('Golden Tower','Bonus'),'x',True),
        ('bh.duration',uw('Black Hole','Duration'),'s',False),
        ('bh.period',uw('Black Hole','Cooldown'),'s',False),
        ('dw.period',uw('Death Wave','Cooldown'),'s',False),
        ('sl.quantity',uw('Spotlight','Quantity'),'count',False),
        ('sl.angle',uw('Spotlight','Angle'),'deg',False),
        ('sl.multiplier',uw('Spotlight','Bonus'),'x',True)]:
        replace_with_delta(name,key,unit,factor=factor)
    replace_with_delta('cf.duration',uw('Chrono Field','Duration'),'s',extra=(catalog_effect(lab('Chrono Field Duration'),'s'),))
    inputs['cf.slow_uncapped_pct'] = Input('pp')
    replace_with_delta('cf.slow_uncapped_pct', uw('Chrono Field', 'Slow %'), 'pp')
    add('cf.slow_pct', ['cf.slow_uncapped_pct'], chrono_field_slow_cap, 'pp',
        'kb/modules/contracts/module-unique-runtime-semantics.md: Chrono Field 90% cap', 'legacy_cap_unverified_current')

    inputs.pop('cf.dr_level',None)
    inputs.pop('cf.dr_unlocked',None)
    inputs['cf.enabled'] = Input('bool', high=1, integer=True)
    add('cf.dr_pct',[catalog_effect(lab('Chrono Field Reduction %'),'pp'),level(lab('Chrono Field Damage Reduction')), 'cf.enabled'],
        lambda p,u,e: p*u*e,'pp','Rend Chrono Field reduction lab; explicit activation gate','catalog_composition_unverified')
    add('cf.uptime',['cf.duration','cf.period','cf.enabled'],lambda d,p,e: e*minimum(1,d/p),
        'fraction','simulators/timing.py:duration_over_cooldown_uptime_fraction; explicit activation gate','legacy_port_unverified')

    # Per-target mechanics. Do not infer target history or how many stacks exist.
    inputs.update({'cl.dc.enabled':Input('bool',high=1,integer=True),
                   'cl.dc.stack_cap':Input('count',integer=True),
                   'cl.shock.stacks':Input('count',integer=True),
                   'cl.thunder.qualified_health_loss_pct':Input('pp',high=100),
                   'cl.smite.active':Input('bool',high=1,integer=True),
                   'cl.smite.successes':Input('count',integer=True),
                   'enemy.wave_hp':Input('hp')})
    shock_source='Rend 1.8.4 Chain Lightning mechanics: separate Shock unlock and lab values; Dimension Core formula inferred'
    add('cl.shock.application_pct',[catalog_effect(lab('Shock Chance'),'pp'),level(lab('Chain Lightning Shock')),'cl.enabled','cl.dc.enabled'],
        lambda p,u,e,dc: minimum(100,p*(1+dc))*u*e,'pp',shock_source,'catalog_interaction_inferred')
    add('cl.shock.target_multiplier',[catalog_effect(lab('Shock Multiplier'),'x'),level(lab('Chain Lightning Shock')),'cl.dc.enabled','cl.dc.stack_cap','cl.shock.stacks'],
        lambda m,u,dc,cap,k: 1+u*(m-1)*(1+dc)*minimum(k,where(dc>0,cap,1)),
        'x',shock_source+'; actual stacks supplied by caller','catalog_interaction_inferred')
    def thunder(cap, lost):
        # Tiny boundary tolerance avoids float artefacts when e.g. 18% / 6 is intended.
        return minimum(cap,10*np.floor(lost/6 + 1e-12))
    add('cl.thunder.reduction_pct',[catalog_effect(lab('Chain Thunder'),'pp'),'cl.thunder.qualified_health_loss_pct'],
        thunder,'pp','Rend Chain Thunder lab description: 10pp per 6pp qualifying health loss; capped per enemy','catalog_interaction_unverified')
    add('cl.smite.damage_per_success',[catalog_effect(uw('Chain Lightning','Smite'),'wave-health-percent'),'enemy.wave_hp','cl.smite.active'],
        lambda p,h,e: h*p/100*e,'damage','Rend Smite: printed percent of current wave HP; explicit activation','catalog_interaction_unverified')
    add('cl.smite.capped_raw_damage',['cl.smite.damage_per_success','cl.smite.successes'],lambda d,n:d*minimum(n,100),
        'damage','Rend Smite: 100-success cap per enemy; raw damage only, not effective damage or Chain Thunder','catalog_interaction_unverified')
    engine = Engine(inputs,rules)
    engine.catalog_version = catalog.version
    engine.game_version = catalog.game_version
    return engine


def compile_account(engine,snapshot,outputs,*,modifiers):
    """Bind captured levels and module inputs, plus explicit runtime modifiers."""
    if (snapshot.catalog_version, snapshot.game_version) != (engine.catalog_version, engine.game_version):
        raise ValueError("account/catalog version mismatch")
    outputs = tuple(outputs)
    required=set(engine._order(outputs)) & engine.inputs.keys()
    state = {name: value for name, value in snapshot.module_inputs.items() if name in required}
    for key,n in snapshot.levels.items():
        for suffix in ('/level','/from_level'):
            name=key.prefix+suffix
            if name in required:
                state[name]=n
    for name,value in modifiers.items():
        if name.startswith('catalog/') or name not in required:
            raise ValueError(f'not an explicit non-catalog input for this request: {name}')
        if name in state:
            raise ValueError(f'modifier would override a captured module input: {name}')
        state[name]=value
    return engine.compile(state,outputs)
