"""Finite-horizon cooldown and coverage math.

Exact for the declared continuous carry-clock/window model and supplied event
trace. Not a game tick emulator, a spatial kill model, or a queue simulator.
"""
from dataclasses import dataclass, replace
import math
from types import MappingProxyType
import numpy as np
from .compiled_engine import Engine, Input, Rule
from .compiled_level_model import compile_account, effect, uw
from .compiled_run_mechanics import build_run_model, perk
from .compiled_mechanics import where, maximum

SOURCE = 'Rend 1.8.4 MVN/GComp descriptions; TowerLoop v29.1.3; explicit continuous carry-clock model'
MAX_CASTS = 1_000_000
TIMING_OUTPUTS=('gt.enabled','bh.enabled','cf.enabled','gt.duration','bh.duration','cf.duration',
                'gt.period','bh.period','cf.period','mvn.period','gcomp.reduction')
CHRONO_FIELD_REPLAY_OUTPUTS = (
    *(effect(uw('Chrono Field', track)) for track in ('Duration', 'Cooldown', 'Slow %')),
    'cf.enabled', 'cf.duration', 'cf.period', 'cf.slow_uncapped_pct', 'cf.slow_pct', 'cf.dr_pct',
    'gcomp.reduction',
)
SHARED_UW_OUTPUTS = tuple(dict.fromkeys((*TIMING_OUTPUTS, *CHRONO_FIELD_REPLAY_OUTPUTS, 'dw.enabled', 'dw.period')))


def _finite(value,name,low=0.,strict=False):
    if isinstance(value,bool) or not isinstance(value,(int,float,np.integer,np.floating)) or not math.isfinite(value) or value<low or (strict and value==low):
        raise ValueError(f'invalid {name}: {value!r}')
    return float(value)


def _readonly(a):
    a.setflags(write=False)
    return a


@dataclass(frozen=True)
class PackageEvent:
    time: float
    kind: str = 'regular'
    def __post_init__(self):
        _finite(self.time,'package time')
        if self.kind not in ('regular','ally'):
            raise ValueError('unknown package kind')


@dataclass(frozen=True)
class Clock:
    name: str
    period: float
    duration: float
    first_due: float
    package_affected: bool
    window_mode: str = 'union'
    pulse_offsets: tuple = (0.,)
    def __post_init__(self):
        if not isinstance(self.name,str) or not self.name.strip():raise ValueError('missing clock name')
        _finite(self.period,'period',strict=True)
        _finite(self.duration,'duration')
        _finite(self.first_due,'first due')
        if not isinstance(self.package_affected,bool):raise ValueError('explicit package eligibility required')
        if self.window_mode not in ('union','extend'):raise ValueError('unsupported window mode')
        offsets=tuple(_finite(x,'pulse offset') for x in self.pulse_offsets)
        if not offsets or offsets[0]!=0 or any(a>=b for a,b in zip(offsets,offsets[1:])):
            raise ValueError('pulse offsets must start at zero and increase')
        if self.window_mode=='extend' and len(offsets)!=1:
            raise ValueError('extended pulsed windows unsupported')
        object.__setattr__(self,'pulse_offsets',offsets)


@dataclass(frozen=True)
class ClockTrace:
    clock: Clock
    horizon: float
    casts: np.ndarray
    windows: np.ndarray
    @property
    def cast_count(self):return len(self.casts)
    @property
    def active_seconds(self):return float(np.sum(self.windows[:,1]-self.windows[:,0]))
    @property
    def uptime(self):return self.active_seconds/self.horizon


def regular_arrivals(events,horizon):
    """Filter Ally packages and times at/after the half-open trace horizon."""
    _finite(horizon,'horizon',strict=True)
    times=[]
    for e in events:
        if not isinstance(e,PackageEvent):raise TypeError('expected typed package events')
        if e.kind=='regular' and e.time<horizon:times.append(e.time)
    return _readonly(np.sort(np.asarray(times,dtype=float)))


def sample_packages(opportunity_times,chance,guaranteed,*,seed):
    """Sample an explicitly supplied opportunity trace. No implicit wave rules.

    chance is probability 0..1. Each opportunity is a Bernoulli trial unless its
    guaranteed flag is true. RNG draws for every opportunity preserve replay.
    """
    times=np.asarray(opportunity_times,dtype=float)
    flags=np.asarray(guaranteed)
    p=_finite(chance,'package chance')
    if p>1 or times.ndim!=1 or flags.shape!=times.shape or flags.dtype!=np.bool_ or not np.all(np.isfinite(times)) or np.any(times<0) or np.any(np.diff(times)<0):
        raise ValueError('invalid package opportunity trace')
    if isinstance(seed,bool) or not isinstance(seed,(int,np.integer)) or seed<0:raise ValueError('explicit nonnegative integer seed required')
    mask=(np.random.default_rng(seed).random(len(times))<p)|flags
    return tuple(PackageEvent(float(t)) for t in times[mask])


def _cast_times(clock,horizon,times,reduction):
    """Invert virtual time t + reduction * N_regular(t).

    At a jump any crossed due thresholds cast at the package timestamp; excess
    progress carries forward. Multiple crossings are distinct modeled casts.
    Package/natural due at same instant is counted once per threshold.
    """
    if not clock.package_affected or reduction==0:times=np.empty(0)
    n=len(times)
    virtual_end=horizon+n*reduction
    if not math.isfinite(virtual_end):raise ValueError('nonfinite virtual horizon')
    bound=max(0.,(virtual_end-clock.first_due)/clock.period)
    if bound>MAX_CASTS:raise ValueError('trace cast budget exceeded')
    # Include possible boundary then filter strictly on wall-clock horizon.
    count=int(math.floor(bound))+1 if virtual_end>=clock.first_due else 0
    if count>MAX_CASTS:raise ValueError('trace cast budget exceeded')
    due=clock.first_due+clock.period*np.arange(count,dtype=float)
    if n:
        post=times+reduction*np.arange(1,n+1,dtype=float)
        k=np.searchsorted(post,due,side='left')
        actual=due-reduction*k
        actual=np.minimum(actual,np.append(times,np.inf)[k])
    else:actual=due
    return _readonly(actual[(actual>=0)&(actual<horizon)])


def _windows(clock,casts,horizon):
    if not len(casts) or not clock.duration:return _readonly(np.empty((0,2),dtype=float))
    if len(casts)*len(clock.pulse_offsets)>MAX_CASTS:raise ValueError('trace window budget exceeded')
    if clock.window_mode=='extend':
        # e_i=max(cast_i,e_{i-1})+duration, vectorized prefix maximum.
        i=np.arange(len(casts),dtype=float);d=clock.duration
        starts=casts
        ends=d*(i+1)+np.maximum.accumulate(casts-d*i)
    else:
        starts=np.sort((casts[:,None]+np.asarray(clock.pulse_offsets)).ravel())
        ends=starts+clock.duration
    mask=starts<horizon
    starts=starts[mask];ends=np.minimum(ends[mask],horizon)
    if not len(starts):return _readonly(np.empty((0,2),dtype=float))
    running=np.maximum.accumulate(ends)
    breaks=np.flatnonzero(starts[1:]>running[:-1])+1
    return _readonly(np.column_stack((starts[np.r_[0,breaks]],running[np.r_[breaks-1,len(starts)-1]])))


def trace_clocks(clocks,horizon,packages,package_reduction):
    """Independent clocks over one common explicit package trace, no time stepping."""
    horizon=_finite(horizon,'horizon',strict=True)
    reduction=_finite(package_reduction,'package reduction')
    times=regular_arrivals(packages,horizon)
    traces={}
    for c in clocks:
        if not isinstance(c,Clock) or c.name in traces:raise ValueError('invalid or duplicate clock')
        casts=_cast_times(c,horizon,times,reduction)
        traces[c.name]=ClockTrace(c,horizon,casts,_windows(c,casts,horizon))
    return MappingProxyType(traces)


def compile_chrono_field_replay(engine, snapshot, *, enabled):
    """Compile the saved loadout before perks, with explicit CF activation."""
    if type(enabled) is not bool:
        raise ValueError('Chrono Field activation must be boolean')
    return compile_account(engine, snapshot, CHRONO_FIELD_REPLAY_OUTPUTS, modifiers={
        'cf.enabled': int(enabled),
        'cf.duration.other_additive': 0,
        'cf.period.other_additive': 0,
        'cf.slow_uncapped_pct.other_additive': 0,
    })


def trace_chrono_field(values, first_due, horizon, packages):
    """Replay CF alone under the explicit carry-clock and union-window model."""
    gate = values['cf.enabled']
    if gate not in (0, 1):
        raise ValueError('invalid Chrono Field gate')
    clocks = (Clock('cf', values['cf.period'], values['cf.duration'], first_due, True),) if gate else ()
    return trace_clocks(clocks, horizon, packages, values['gcomp.reduction']).get('cf')


def compile_no_perk_cooldowns(engine, snapshot, *, enabled, available):
    """Compile all four weapon clocks for an explicitly unperked scenario."""
    weapons = ('gt', 'bh', 'cf', 'dw')
    if set(enabled) != set(weapons) or set(available) != {'bh', 'cf'}:
        raise ValueError('explicit GT, BH, CF and DW activation and BH/CF availability are required')
    if any(type(value) is not bool for value in (*enabled.values(), *available.values())):
        raise ValueError('weapon states must be boolean')
    if any(enabled[name] and not available[name] for name in available):
        raise ValueError('an unavailable weapon cannot be enabled')

    levels = dict(snapshot.levels)
    for pick in (26, 27):
        track = perk(pick)
        if levels.get(track, 0) != 0:
            raise ValueError('no-perk cooldown replay cannot consume existing UW perk picks')
        levels[track] = 0
    modifiers = {name + '.enabled': int(enabled[name]) for name in weapons}
    modifiers.update({f'run.uw.{name}.available': int(value) for name, value in available.items()})
    modifiers.update({name + '.period.other_additive': 0 for name in weapons})
    modifiers.update({name + '.duration.other_additive': 0 for name in ('gt', 'bh', 'cf')})
    modifiers.update({'run.perks_allowed': 0, 'cf.slow_uncapped_pct.other_additive': 0})
    return compile_account(engine, replace(snapshot, levels=levels), SHARED_UW_OUTPUTS, modifiers=modifiers)


def overlap_seconds(a,b):
    """Intersection of two unions of active windows."""
    if a.horizon!=b.horizon:raise ValueError('trace horizons differ')
    x,y=a.windows,b.windows
    if not len(x) or not len(y):return 0.
    # Integral of y's active indicator, evaluated at x's two boundaries.
    lengths=y[:,1]-y[:,0]
    prefix=np.r_[0.,np.cumsum(lengths)]
    def integral(t):
        k=np.searchsorted(y[:,1],t,side='right')
        return prefix[k]+np.clip(t-np.append(y[:,0],np.inf)[k],0.,np.append(lengths,0.)[k])
    return float(np.sum(integral(x[:,1])-integral(x[:,0])))


def time_weighted_multiplier(traces,multipliers):
    """Uniform-time product of named active-window multipliers, NOT kill-weighted."""
    if not multipliers: return 1.
    selected=[(traces[name],_finite(f,'active multiplier')) for name,f in multipliers.items()]
    h=selected[0][0].horizon
    if any(t.horizon!=h for t,_ in selected):raise ValueError('trace horizons differ')
    boundaries=np.unique(np.concatenate([np.array([0.,h])]+[t.windows.ravel() for t,_ in selected]))
    starts=boundaries[:-1];width=np.diff(boundaries);product=np.ones(len(starts))
    for t,f in selected:
        w=t.windows
        active=(np.searchsorted(w[:,0],starts,side='right')-np.searchsorted(w[:,1],starts,side='right'))>0
        product*=np.where(active,f,1.)
    return float(np.dot(width,product)/h)


def periodic_active_seconds(period,duration,first_due,horizon):
    """Exact no-package union coverage, scalar or vectorized, no trace allocation."""
    if any(isinstance(x,np.ndarray) for x in (period,duration,first_due,horizon)):
        p,d,f,h=np.broadcast_arrays(period,duration,first_due,horizon)
        if not all(np.all(np.isfinite(x)) for x in (p,d,f,h)) or np.any(p<=0) or np.any(d<0) or np.any(f<0) or np.any(h<=0):
            raise ValueError('invalid periodic inputs')
        remaining=np.maximum(h-f,0.);cycles=np.floor(remaining/p)
        return cycles*np.minimum(d,p)+np.minimum(np.minimum(d,p),np.maximum(0.,remaining-cycles*p))
    p=_finite(period,'period',strict=True);d=_finite(duration,'duration')
    f=_finite(first_due,'first due');h=_finite(horizon,'horizon',strict=True)
    remaining=max(h-f,0.);cycles=math.floor(remaining/p);active=min(d,p)
    return cycles*active+min(active,max(0.,remaining-cycles*p))


def trace_from_values(values,first_due,horizon,packages,*,additional_clocks=()):
    """Consume one compiled run-model output snapshot. Phases are caller supplied.

    GT uses extending active windows; BH/CF use non-stacking union coverage.
    Additional clocks may express DW pulses, bots or guardian clocks explicitly.
    This helper does not infer their periods, queues, delays or spatial effects.
    """
    required=set(TIMING_OUTPUTS)
    if missing:=required-values.keys():raise ValueError(f'missing timing outputs: {sorted(missing)}')
    mvn=_finite(values['mvn.period'],'MVN period')
    clocks=[]
    for name in ('gt','bh','cf'):
        gate=values[name+'.enabled']
        if gate not in (0,1):raise ValueError('invalid UW gate')
        if not gate:continue
        if name not in first_due:raise ValueError(f'missing first due for {name}')
        period=mvn if mvn>0 and name in ('gt','bh') else values[name+'.period']
        clocks.append(Clock(name,period,values[name+'.duration'],first_due[name],True,'extend' if name=='gt' else 'union'))
    if mvn>0:
        members=[c for c in clocks if c.name in ('gt','bh')]
        if len(members)>1 and members[0].first_due!=members[1].first_due:raise ValueError('MVN members need a shared first due')
    return trace_clocks([*clocks,*additional_clocks],horizon,packages,values['gcomp.reduction'])


def trace_shared_cooldowns(values, first_due, horizon, packages):
    """Add Death Wave cast events to the compiled GT/BH/CF active windows."""
    if values['dw.enabled'] not in (0, 1):
        raise ValueError('invalid Death Wave gate')
    additional = ()
    if values['dw.enabled']:
        if 'dw' not in first_due:
            raise ValueError('missing first due for dw')
        mvn = _finite(values['mvn.period'], 'MVN period')
        if mvn > 0 and any(values[name + '.enabled'] and name in first_due and first_due[name] != first_due['dw']
                           for name in ('gt', 'bh')):
            raise ValueError('MVN members need a shared first due')
        additional = (Clock('dw', mvn if mvn > 0 else values['dw.period'], 0, first_due['dw'], True),)
    return trace_from_values(values, first_due, horizon, packages, additional_clocks=additional)


def compare_timing_observations(traces, observations, *, timestamp_tolerance, overlap_tolerance):
    """Compare one synchronized opening against its supplied cast and window observations."""
    timestamp_tolerance = _finite(timestamp_tolerance, 'timestamp tolerance')
    overlap_tolerance = _finite(overlap_tolerance, 'overlap tolerance')
    if set(traces) != set(observations) or not {'gt', 'bh'}.issubset(traces):
        raise ValueError('observations must explicitly cover each traced weapon, including GT and BH')

    reports = {}
    observed_traces = {}
    for name, expected in traces.items():
        row = observations[name]
        casts = np.asarray(row['casts'], dtype=float)
        if casts.ndim != 1 or not np.isfinite(casts).all() or np.any(casts < 0) or np.any(casts >= expected.horizon) or np.any(np.diff(casts) < 0):
            raise ValueError(f'{name} cast timestamps must be sorted inside the trace horizon')
        windows = np.asarray(row['active_windows'], dtype=float)
        if not windows.size:
            windows = np.empty((0, 2))
        if (
            windows.ndim != 2 or windows.shape[1] != 2 or not np.isfinite(windows).all()
            or np.any(windows[:, 0] < 0) or np.any(windows[:, 1] > expected.horizon)
            or np.any(windows[:, 1] <= windows[:, 0]) or np.any(windows[1:, 0] <= windows[:-1, 1])
        ):
            raise ValueError(f'{name} active windows must be clipped, positive and merged')
        observed_traces[name] = ClockTrace(expected.clock, expected.horizon, casts, windows)
        reports[name] = {
            'casts': _timing_difference(expected.casts, casts, timestamp_tolerance),
            'window_edges': _timing_difference(expected.windows, windows, timestamp_tolerance),
        }

    expected_seconds = overlap_seconds(traces['gt'], traces['bh'])
    observed_seconds = overlap_seconds(observed_traces['gt'], observed_traces['bh'])
    error = abs(expected_seconds - observed_seconds)
    enough_events = all(observed_traces[name].cast_count > 0 for name in ('gt', 'bh'))
    within_tolerance = (
        error <= overlap_tolerance
        and all(check['within_tolerance'] for report in reports.values() for check in report.values())
    )
    return {
        'status': ('match' if within_tolerance else 'mismatch') if enough_events else 'insufficient_events',
        'weapons': reports,
        'gt_bh_overlap': {'observed_seconds': observed_seconds, 'modeled_seconds': expected_seconds,
                          'absolute_error_seconds': error, 'tolerance_seconds': overlap_tolerance},
    }


def _timing_difference(modeled, observed, tolerance):
    comparable = modeled.shape == observed.shape
    error = float(np.max(np.abs(modeled - observed), initial=0.)) if comparable else None
    return {
        'observed_count': len(observed),
        'modeled_count': len(modeled),
        'max_absolute_error_seconds': error,
        'tolerance_seconds': tolerance,
        'within_tolerance': comparable and error <= tolerance,
    }


def build_timing_model(catalog,tables):
    """Fast vectorized finite-horizon no-package coverage in the same DAG.

    Event-driven package coverage is deliberately a separate trace evaluation.
    Existing mean-clock proxy outputs retain their historical status.
    """
    parent=build_run_model(catalog,tables)
    inputs,rules=dict(parent.inputs),dict(parent.rules)
    inputs['timing.horizon']=Input('s',low=1e-12)
    for name in ('gt','bh','cf'):
        inputs['timing.'+name+'.first_due']=Input('s')
        period='timing.'+name+'.natural_period'
        if name in ('gt','bh'):
            rules[period]=Rule((name+'.period','mvn.period'),lambda p,m:where(m>0,m,p),'s',SOURCE,'conditional_model')
        else:rules[period]=Rule((name+'.period',),lambda p:p,'s',SOURCE,'conditional_model')
        rules['timing.'+name+'.no_package_active_seconds']=Rule((period,name+'.duration','timing.'+name+'.first_due','timing.horizon',name+'.enabled'),
            lambda p,d,f,h,e:e*periodic_active_seconds(p,d,f,h),'s',SOURCE,'exact_given_model')
        rules['timing.'+name+'.no_package_uptime']=Rule(('timing.'+name+'.no_package_active_seconds','timing.horizon'),lambda a,h:a/h,'fraction',SOURCE,'exact_given_model')
    e=Engine(inputs,rules);e.catalog_version=catalog.version;e.game_version=catalog.game_version
    return e
