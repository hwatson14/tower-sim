"""Pinned SDK wave-base model, adapted to vectorized and dense cold-path lookup.

Source: BeardedUnicorn/TheTowerSDK 4.0.0, commit 68a25a70f4ddbcea38967abff8a549dc5504c499,
src/mechanics/waves/base-empirical-scaling.ts and scaling-regression-profile.ts.
Copyright (c) 2026 TmRxJD and contributors; derived upstream from tower-idle-toolkit
by skye (ISC). MIT and ISC notices in kb/enemies/sources/TheTowerSDK-v4.0.0-LICENSE-NOTICE.txt.

This is a port of the SDK model, not independent gameplay certification.
League and tournament-testing contexts must never be silently interchanged.
"""
import json
import math
from pathlib import Path
from types import MappingProxyType
import numpy as np
from .compiled_wave import _ints

SDK_VERSION='4.0.0'
SDK_COMMIT='68a25a70f4ddbcea38967abff8a549dc5504c499'
SDK_SOURCE=f'TheTowerSDK {SDK_VERSION} {SDK_COMMIT}; base-wave formula model; explicit context'
_CONTEXTS=('campaign','league','testing')
_HEALTH_GROUPS=((5,10,25,50),(60,100,200,900),(72,83,94,107))


class SDKWaveFormula:
    def __init__(self,profile):
        if (profile.get('schema_version'),profile.get('sdk_version'),profile.get('source_commit'))!=(1,SDK_VERSION,SDK_COMMIT):
            raise ValueError('unrecognized SDK profile')
        self.max_wave=int(profile['max_wave'])
        if self.max_wave!=100000:raise ValueError('unexpected source horizon')
        self.pressure=np.asarray(profile['tier_pressure'],dtype=np.float64)
        self.attenuation=np.asarray(profile['damage_attenuation'],dtype=np.float64)
        if self.pressure.shape!=(25,) or self.attenuation.shape!=(25,) or not np.all(np.isfinite(self.pressure)) or np.any(self.pressure[1:]<=0) or np.any(self.attenuation[10:]<=0):
            raise ValueError('invalid tier vectors')
        self.pressure.setflags(write=False);self.attenuation.setflags(write=False)
        self.health=profile['health'];self.damage=profile['damage']
        self.league_tiers=dict(profile['league_tiers'])
        if self.league_tiers!={'Copper':1,'Silver':3,'Gold':5,'Platinum':8,'Champion':12,'Legend':17,'Mythic':23}:
            raise ValueError('unrecognized tournament tiers')

    @classmethod
    def load(cls,path):return cls(json.loads(Path(path).read_text(encoding='utf-8')))

    @staticmethod
    def _power(w,terms,t):
        product=np.ones(np.broadcast_shapes(w.shape,t.shape),dtype=np.float64)
        for term in terms:
            if term.get('crossBand'):
                r=(w*842937507)//(2**32)
                n=(r+(w-r)//2)//64
            elif term.get('exponentFromWaveShift10'):
                n=w//1024
            else:n=w//term['divisor']
            if 'skipWhenTier' in term:n=np.where(t==term['skipWhenTier'],0,n)
            product*=np.power(term['base'],n)
        return product

    @staticmethod
    def _addon(t,body):
        arr=np.asarray([0.]*10+list(body['tierExpAddon_t10_14'])+[body['tierExpCap_t15plus']]*10,dtype=float)
        return arr[t]

    def raw_values(self,stat,tier,wave,context):
        """Array/scalar source formula; may return inf at unsupported float64 depths.

        Health is intentionally unfloored (SDK computeWaveBaseHealthRaw).
        Attack follows SDK computeWaveBaseDamage's flooring.
        Dense runtime provider refuses nonfinite values.
        """
        if stat not in ('health','attack') or context not in _CONTEXTS:raise ValueError('unknown stat/context')
        t=np.asarray(_ints(tier,1,24,'SDK tier'),dtype=np.int64)
        w=np.asarray(_ints(wave,1,self.max_wave,'SDK wave'),dtype=np.int64)
        t,w=np.broadcast_arrays(t,w)
        p=self.health if stat=='health' else self.damage
        body=p['body']
        tourn=context!='campaign'
        # SDK defines different exponents for actual league vs test conditions.
        if context=='campaign':exp=body['baseExp'];a,b=body['aNonTournament'],body['bNonTournament']
        else:
            test=context=='testing'
            if stat=='health':exp=body['tournamentBaseExpNoLeague' if test else 'tournamentBaseExp']
            else:exp=body['tournamentBaseExp' if test else 'tournamentBaseExpNoLeague']
            a,b=body['a'],body['b']
        with np.errstate(over='ignore',invalid='ignore'):
            linear=np.power(w.astype(float),exp+self._addon(t,body))*a+b*w+body['c']
            if stat=='health':
                coeff={x['divisor']:x['coeff'] for x in p['polynomialTerms']}
                envelope=np.ones(w.shape,dtype=float)
                for group in _HEALTH_GROUPS:
                    subtotal=np.zeros(w.shape,dtype=float)
                    for divisor in group:subtotal+=coeff[divisor]*(w//divisor)
                    envelope+=subtotal
                envelope*=self._power(w,p['powChain'],t)
                value=envelope*linear
                if tourn:
                    value*=np.power(p['wave100Mult'],(w-1)//100)
                    value*=np.power(p['tournamentWavePowBase'],w)
                value*=self.pressure[t]
            else:
                envelope=np.ones(w.shape,dtype=float)
                for term in p['polynomialTerms']:envelope+=term['coeff']*(w//term['divisor'])
                envelope*=self._power(w,p['powChain'],t)
                extra=self._power(w,p['powChainTierGt6'],t)
                envelope*=np.where(t>6,extra,1.)
                envelope*=self._power(w,p['powChainLate'],t)
                value=envelope*linear
                if tourn:value*=np.power(p['wave100Mult'],(w-1)//100)
                tier_scale=np.where(t<4,p['tierBranchLt4'],np.where(t<7,p['tierBranchLt7'],p['tierScale']))
                divisor=np.where(t>=10,self.attenuation[t],1.)
                value=np.floor(value*self.pressure[t]*tier_scale/divisor)
        return float(value) if value.ndim==0 else value


class SDKEnemyCurves:
    """Precompute finite-horizon SDK base-wave arrays once, then index in the DAG.

    Campaign T1–T24. Tournament columns only when an explicit 'league' or
    'testing' context is supplied; no auto-detection from historical tables.
    A provider's horizon and context are immutable for the session.
    """
    def __init__(self,formula,*,max_wave=30000,tournament_context=None):
        self.max_wave=int(_ints(max_wave,1,formula.max_wave,'SDK curve horizon'))
        if tournament_context not in (None,'league','testing'):raise ValueError('explicit tournament context required')
        self.tournament_context=tournament_context
        self.leagues_by_rend_tier = MappingProxyType({f'{tier}+': name for name, tier in formula.league_tiers.items()})
        self.source_max_wave = formula.max_wave
        self.columns=tuple([f'Tier {n}' for n in range(1,25)]+(list(formula.league_tiers) if tournament_context else []))
        self.source=SDK_SOURCE+f'; tournament context {tournament_context or "excluded"}; max wave {self.max_wave}'
        self.status='sdk_model_parity_not_game_certified'
        waves=np.arange(1,self.max_wave+1,dtype=np.int64)
        self.values={}
        for stat in ('health','attack'):
            rows=[]
            for tier in range(1,25):rows.append(formula.raw_values(stat,tier,waves,'campaign'))
            if tournament_context:
                for name in formula.league_tiers:rows.append(formula.raw_values(stat,formula.league_tiers[name],waves,tournament_context))
            a=np.stack(rows);a.setflags(write=False);self.values[stat]=a

    def column_id(self,name):
        if name not in self.columns:raise ValueError(f'unsupported SDK tier/context: {name}')
        return self.columns.index(name)

    def lookup(self,stat,column,wave,interpolate):
        if stat not in self.values:raise ValueError('unknown SDK enemy stat')
        if np.any(np.asarray(interpolate)!=0):raise ValueError('SDK model is formula-derived; no interpolation mode')
        c=_ints(column,0,len(self.columns)-1,'SDK column')
        w=_ints(wave,1,self.max_wave,'SDK wave')
        if isinstance(c,int) and isinstance(w,int):
            v=float(self.values[stat][c,w-1])
            if not np.isfinite(v) or v<=0:raise ValueError('unsupported SDK value')
            return v
        v=self.values[stat][c,np.asarray(w)-1]
        if np.any(~np.isfinite(v)|(v<=0)):raise ValueError('unsupported SDK value')
        return v

    def replay_rend_tournament(self, run, *, health_wave, attack_wave, observations=None):
        """Evaluate base stats for a Rend league run at explicitly supplied enemy waves.

        Optional observations are base-wave values at those exact waves. They
        need their displayed resolution, before any scenario or enemy modifiers.
        """
        if self.tournament_context != 'league':
            raise ValueError('Rend tournament replay requires an actual-league provider')
        if not isinstance(run, dict) or run.get('runType') != 'tournament':
            raise ValueError('expected a recorded Rend tournament run')
        tier = run.get('tier')
        league = self.leagues_by_rend_tier.get(tier) if isinstance(tier, str) else None
        if league is None or run.get('league', league) != league:
            raise ValueError('Rend tournament tier does not identify the stated league')
        display = run.get('wave')
        if isinstance(display, str) and display.isascii() and display.isdecimal():
            display = int(display)
        display = _scalar_wave(display, self.source_max_wave, 'recorded display wave')
        bound = min(display, self.max_wave)
        waves = {
            'health': _scalar_wave(health_wave, bound, 'enemy health wave'),
            'attack': _scalar_wave(attack_wave, bound, 'enemy attack wave'),
        }
        column = self.column_id(league)
        base = {stat: self.lookup(stat, column, wave, 0) for stat, wave in waves.items()}
        comparisons = {}
        if observations is not None:
            if not isinstance(observations, dict) or not observations.keys() <= base.keys():
                raise ValueError('expected base health or attack observations')
            for stat, observed in observations.items():
                if not isinstance(observed, dict) or not {'displayed', 'resolution'} <= observed.keys():
                    raise ValueError('each observation requires a displayed value and resolution')
                displayed, resolution = observed['displayed'], observed['resolution']
                if any(type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in (displayed, resolution)):
                    raise ValueError('displayed value and resolution must be positive and finite')
                error = base[stat] - displayed
                comparisons[stat] = {'displayed': displayed, 'resolution': resolution, 'error': error,
                                     'matches_display_precision': abs(error) <= resolution / 2}
        return {'league': league, 'rend_tier': tier, 'recorded_display_wave': display,
                'enemy_waves': waves, 'base_stats': base, 'observations': comparisons}


def _scalar_wave(number, bound, name):
    value = _ints(number, 1, bound, name)
    if not isinstance(value, int):
        raise ValueError(f'expected a scalar {name}')
    return value
