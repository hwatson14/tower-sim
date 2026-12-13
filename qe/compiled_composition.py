"""Core panel composition on the same compiled runtime.

Catalog lookups, owned levels, equipped flags and runtime modifiers are separate.
Rend panel formulas are conditional reference models, not live game certification.
"""
import math
import re
import numpy as np
from .compiled_engine import Engine, Input, Rule
from .compiled_catalog import TrackId
from .compiled_level_model import build_level_model, effect, level, lab
from .compiled_mechanics import minimum, where


SOURCE = 'Rend 1.8.4 Workshop Actual Values term composition; historical calibration only'


def ws(domain, name):
    return TrackId('workshop' + domain, name)


def enhancement(name):
    return TrackId('workshopPlus', name)


def card(name, track='default'):
    return TrackId('card', name, track)


def vault(name):
    return TrackId('vaultTree', name)


def slot(name, track):
    return TrackId('moduleSlot', name, track)


def _lookup(table, n, *, active=True):
    if not isinstance(n, np.ndarray) and not isinstance(active, np.ndarray):
        if not active:
            return 0.
        result = float(table[int(n)])
        if not math.isfinite(result):
            raise ValueError('required catalog value missing')
        return result
    idx = np.asarray(n, dtype=np.intp) if isinstance(n, np.ndarray) else int(n)
    result = table[idx]
    if np.any(np.asarray(active, dtype=bool) & ~np.isfinite(result)):
        raise ValueError('required catalog value missing')
    return where(active, result, 0.)


def _display_table(track, suffix, zero):
    """Only for explicitly reviewed simple card/Vault displays, not generic text parsing."""
    table = np.full(track.max_level + 1, np.nan)
    table[0] = zero
    pattern = re.compile(r'\+?([0-9]+(?:\.[0-9]+)?)' + re.escape(suffix))
    for n, row in track.rows.items():
        if n == 0:
            continue
        m = pattern.fullmatch(str(row.get('effectDisplay', '')).strip())
        if m:
            table[n] = float(m.group(1))
    table.setflags(write=False)
    return table


def _numeric_table(track, zero=None):
    table = np.full(track.max_level + 1, np.nan)
    for n in track.rows:
        try:
            table[n] = track.effect(n)
        except ValueError:
            pass
    if zero is not None and not np.isfinite(table[0]):
        table[0] = zero
    table.setflags(write=False)
    return table


def build_composed_model(catalog):
    """Extend tranche 2 without a parallel formula authority for shared outputs."""
    parent = build_level_model(catalog)
    inputs, rules = dict(parent.inputs), dict(parent.rules)

    def add(name, deps, fn, unit, source=SOURCE, status='rend_composition_unverified'):
        inputs.pop(name, None)
        rules[name] = Rule(tuple(deps), fn, unit, source, status)
        return name

    def primitive(name, unit='x', low=0., high=np.inf, integer=False):
        inputs[name] = Input(unit, low=low, high=high, integer=integer)
        return name

    def numeric(k, unit, zero=None):
        track = catalog.tracks[k]
        if track.effect_basis != 'base' or track.effect_unit not in (unit, 'catalog_raw'):
            raise ValueError(f'unreviewed units/basis: {k}')
        name = effect(k)
        if zero is not None:
            table = _numeric_table(track, zero)
            add(name, [level(k)], lambda n, t=table: _lookup(t, n), unit,
                track.source + '; explicit neutral effect before research', 'catalog_base_unverified')
        return name

    def display(k, suffix, unit, zero):
        track = catalog.tracks[k]
        table = _display_table(track, suffix, zero)
        return add(effect(k), [level(k)], lambda n, t=table: _lookup(t, n), unit,
                   track.source + '; reviewed display interpretation', 'catalog_display_unverified')

    def lab_factor(name):
        return numeric(lab(name), 'x', 1.)

    def lab_pp(name):
        return numeric(lab(name), 'pp', 0.)

    def plus(name):
        return numeric(enhancement(name), 'x')

    def vault_pp(name):
        return display(vault(name), '%', 'pp', 0.)

    def vault_factor(name):
        return add('vault.'+name+'.factor', [vault_pp(name)], lambda p: 1+p/100, 'x')

    def card_term(name, unit, mastery=False):
        # Level zero is not a usable equipped card. Active mastery at research
        # level zero is deliberately unsupported until its unlock effect is verified.
        base = display(card(name), 'x' if unit=='x' else '%', unit, 1. if unit=='x' else 0.)
        active = primitive('card.'+name+'.equipped', 'bool', high=1, integer=True)
        neutral = 1. if unit=='x' else 0.
        deps = [base, level(card(name)), active]
        if mastery:
            k = lab(name+' Mastery')
            table = _numeric_table(catalog.tracks[k])
            unlock = level(card(name,'masteryUnlock'))
            m = add('card.'+name+'.mastery_effect', [level(k),unlock,active],
                    lambda n,u,e,t=table: _lookup(t,n,active=(u>0)&(e>0)), unit,
                    catalog.tracks[k].source+'; gated by separate unlock and equip')
            deps += [m, unlock]
        def compose(b,n,a,m=0.,u=0.):
            invalid = (a>0)&(n==0)
            if np.any(invalid) if isinstance(invalid, np.ndarray) else invalid:
                raise ValueError('cannot equip a level-zero card')
            value = b*where(u>0,m,1.) if unit=='x' else b+where(u>0,m,0.)
            return where(a>0,value,neutral)
        return add('card.'+name+'.effective',deps,compose,unit)

    for role in ('Cannon','Armor','Generator','Core'):
        pre='module.'+role.lower()
        for label,track,labname in [('main','multiplierEfficiency','Bonus'),('substat','substatEfficiency','Substats')]:
            k=slot(role,track)
            # Rend defines saved efficiency level as the stone percentage, not
            # its zero-based internal upgrade index. Lab adds percentage points.
            if k not in catalog.tracks:
                raise ValueError(f'missing slot track: {k}')
            add(pre+'.'+label+'_efficiency',[level(k),lab_pp('Assist Module '+labname+' - '+role)],lambda s,l:(s+l)/100,'fraction',
                'Rend 1.8.4 moduleSlot notes: saved stone percent + assist lab points')
        pm=primitive(pre+'.primary_full_multiplier',low=1.)
        am=primitive(pre+'.assist_full_multiplier',low=1.)
        ae=primitive(pre+'.assist_equipped','bool',high=1,integer=True)
        add(pre+'.main_factor',[pm,am,pre+'.main_efficiency',ae],lambda p,a,e,g:p*(1+(a-1)*e*g),'x',
            'qe/query_module_policy.py:_scaled_main_value; explicit raw rarity/slot main multipliers')

    def sub(name,role,unit):
        pre='module.'+role.lower()
        p=primitive(name+'.primary_substat',unit)
        a=primitive(name+'.assist_substat',unit)
        return add(name+'.effective_substat',[p,a,pre+'.substat_efficiency',pre+'.assist_equipped'],lambda p,a,e,g:p+a*e*g,unit)

    def multiplicative(name,domain,wsname,labname,enh,cardname,vaultname,role=None,regen=False,dissonance=False):
        deps=[numeric(ws(domain,wsname),'catalog_raw'),lab_factor(labname),plus(enh),card_term(cardname,'x',True),
              primitive(name+'.relic_bonus_pp','pp'),vault_factor(vaultname),primitive(name+'.runtime_factor')]
        if role:
            deps += ['module.'+role.lower()+'.main_factor']
        if regen:
            deps += [sub(name,'Armor','pp')]
        if dissonance:
            deps += [primitive(name+'.dissonance_factor')]
        def compute(base,l,e,c,r,v,run,*extra):
            result=base*l*e*c*(1+r/100)*v*run
            for i,term in enumerate(extra):
                result*=1+term/100 if regen and i==0 else term
            return result
        add(name,deps,compute,'hp/s' if regen else 'hp' if name=='tower.hp' else 'damage' if name=='tower.damage' else 'attacks/s')

    multiplicative('tower.damage','Attack','Damage','Damage','Damage +','Damage','power.attack.damage','Cannon',dissonance=True)
    multiplicative('tower.hp','Defense','Health','Health','Health +','Health','power.defense.health','Armor',dissonance=True)
    multiplicative('tower.regen','Defense','Health Regen','Health Regen','Health Regen +','Health Regen','power.defense.healthRegen',regen=True)
    multiplicative('tower.attack_speed','Attack','Attack Speed','Attack Speed','Attack Speed +','Attack Speed','power.attack.attackSpeed')

    add('tower.crit_factor',[numeric(ws('Attack','Critical Factor'),'catalog_raw'),lab_factor('Critical Factor'),sub('tower.crit_factor','Cannon','x'),plus('Critical Factor +'),primitive('tower.crit_factor.relic_bonus_pp','pp'),vault_factor('power.attack.critFactor'),primitive('tower.crit_factor.runtime_factor')],
        lambda b,l,s,e,r,v,run:(b*l+s)*e*(1+r/100)*v*run,'x')
    add('tower.crit_chance_raw_pct',[numeric(ws('Attack','Critical Chance'),'catalog_raw'),sub('tower.crit_chance','Cannon','pp'),primitive('tower.crit_chance.relic_bonus_pp','pp'),vault_pp('power.attack.criticalChance'),primitive('tower.crit_chance.runtime_additive_pp','pp')],lambda *a:sum(a),'pp')
    add('tower.defense_raw_pct',[numeric(ws('Defense','Defense Percent'),'catalog_raw'),lab_pp('Defense %'),sub('tower.defense','Armor','pp'),card_term('Extra Defense','pp',True),primitive('tower.defense.relic_bonus_pp','pp'),vault_pp('power.defense.defense'),primitive('tower.defense.runtime_additive_pp','pp')],lambda *a:sum(a),'pp')
    add('tower.defense_pct',['tower.defense_raw_pct'],lambda x:minimum(98.,x),'pp','kb/global-rules/tables/game-mechanic-stat-caps.csv: tower defense 98% cap','legacy_cap_unverified_current')
    add('tower.thorns_pct',[numeric(ws('Defense','Thorns'),'catalog_raw'),sub('tower.thorns','Armor','pp'),primitive('tower.thorns.relic_bonus_pp','pp'),primitive('tower.thorns.other_additive_pp','pp')],lambda *a:sum(a),'pp')
    add('wall.ratio_pct',[numeric(ws('Defense','Wall Health'),'catalog_raw'),lab_pp('Wall Health'),sub('wall.ratio','Armor','pp'),plus('Wall Health +'),primitive('wall.ratio.other_additive_pp','pp')],lambda b,l,s,e,o:(b+l+s+o)*e,'pp')
    add('economy.coins_per_kill_base',[numeric(ws('Utility','Coins / Kill Bonus'),'catalog_raw'),lab_factor('Coins / Kill Bonus'),sub('economy.coins_per_kill','Generator','x'),plus('Coin Bonus +'),vault_factor('power.utility.coinsKill'),primitive('economy.coins_per_kill.runtime_factor')],lambda b,l,s,e,v,run:(b*l+s)*e*v*run,'x')
    free_card=card_term('Free Upgrades','pp')
    for category in ('Attack','Defense','Utility'):
        name='free_upgrade.'+category.lower()+'_pct'
        v=category.lower()
        add(name,[numeric(ws('Utility','Free '+category+' Upgrade'),'catalog_raw'),sub(name,'Generator','pp'),free_card,primitive(name+'.relic_bonus_pp','pp'),plus('Free Upgrades +'),vault_factor('power.utility.free'+category+'Upgrade'),primitive(name+'.runtime_additive_pp','pp')],lambda b,s,c,r,e,v,o:(b+s+c+o)*(1+r/100)*e*v,'pp')
    add('free_upgrade.expected_triggers_per_roll',['free_upgrade.attack_pct','free_upgrade.defense_pct','free_upgrade.utility_pct'],lambda a,d,u:(a+d+u)/100,'count','Rend free-upgrade expectation is linear even above 100%; not successful purchases','conditional_expectation')
    add('bhd.expected_multiplier',['free_upgrade.expected_triggers_per_roll',primitive('bhd.bonus_per_trigger','fraction'),primitive('bhd.roll_events_per_landed_wave','count'),primitive('bhd.equipped','bool',high=1,integer=True)],lambda n,b,r,e:1+n*b*r*e,'x','Rend BHD effect: conditional expected triggers, not measured CPH','conditional_expectation')
    add('bhd.realized_multiplier',[primitive('bhd.trigger_count','count',integer=True),'bhd.bonus_per_trigger','bhd.equipped'],lambda n,b,e:1+n*b*e,'x','Rend BHD effect: explicit observed trigger count','conditional_model')
    engine=Engine(inputs,rules)
    engine.catalog_version=catalog.version
    engine.game_version=catalog.game_version
    return engine
