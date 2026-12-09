"""First migration slice. Inputs are explicit resolved primitives, not a live save."""
import math

import numpy as np
from .compiled_engine import Engine, Input, Rule


def maximum(a, b):
    return np.maximum(a, b) if isinstance(a, np.ndarray) or isinstance(b, np.ndarray) else max(a, b)


def minimum(a, b):
    return np.minimum(a, b) if isinstance(a, np.ndarray) or isinstance(b, np.ndarray) else min(a, b)


def where(condition, yes, no):
    return np.where(condition, yes, no) if isinstance(condition, np.ndarray) or isinstance(yes, np.ndarray) or isinstance(no, np.ndarray) else (yes if condition else no)


INPUTS = {
    "tower.hp": Input("hp"), "tower.regen": Input("hp/s"),
    "wall.ratio_pct": Input("pp"), "wall.multiplier": Input("x"),
    "wall.fortification": Input("x"), "wall.regen_pct": Input("pp"),
    "tower.thorns_pct": Input("pp"), "wall.thorns_level": Input("level", integer=True),
    "cf.dr_level": Input("level", high=30, integer=True), "cf.dr_unlocked": Input("bool", high=1, integer=True),
    "cf.duration": Input("s"), "cf.period": Input("s", low=1e-12),
    "tower.damage": Input("damage"), "cl.multiplier": Input("x"),
    "cl.quantity": Input("count", integer=True), "cl.chance_pct": Input("pp", high=100),
    "cl.enabled": Input("bool", high=1, integer=True), "cl.eligible_hits_per_s": Input("1/s"),
    "sl.quantity": Input("count", integer=True), "sl.angle": Input("deg", high=360), "sl.multiplier": Input("x"),
    "gt.duration": Input("s"), "gt.period": Input("s", low=1e-12),
    "bh.duration": Input("s"), "bh.period": Input("s", low=1e-12),
    "gt.multiplier": Input("x"), "bh.multiplier": Input("x"),
    "dw.period": Input("s", low=1e-12), "gt.enabled": Input("bool", high=1, integer=True),
    "bh.enabled": Input("bool", high=1, integer=True), "dw.enabled": Input("bool", high=1, integer=True),
    "mvn.enabled": Input("bool", high=1, integer=True), "mvn.offset": Input("s", low=-1e6),
    "gcomp.reduction": Input("s"), "package.chance_pct": Input("pp", high=100),
    "wave.seconds": Input("s", low=1e-12),
}

RULES = {}

def rule(name, deps, unit, source, fn, status="legacy_port_unverified"):
    RULES[name] = Rule(tuple(deps.split()), fn, unit, source, status)

rule("wall.hp_pre_fort", "tower.hp wall.ratio_pct wall.multiplier", "hp", "qe/run_plan.py:derive_wall_hp_from_qe_primitives", lambda hp, pp, m: hp * (pp / 100) * m)
rule("wall.hp_final", "wall.hp_pre_fort wall.fortification", "hp", "qe/query_derived_composites.py:wall_health_display_final", lambda hp, fort: hp * fort)
rule("wall.regen", "tower.regen wall.regen_pct", "hp/s", "qe/run_plan.py:derive_wall_regen_hp_per_second", lambda r, pp: r * (pp / 100))
rule("wall.thorns_pct", "tower.thorns_pct wall.thorns_level", "pp", "qe/run_plan.py:derive_wall_thorns_contact_damage_pct", lambda t, l: t * (l / 100))
rule("cf.dr_pct", "cf.dr_level cf.dr_unlocked", "pp", "qe/run_plan.py:derive_chrono_field_damage_reduction_pct", lambda l, u: where((l > 0) & (u > 0), 10.5 + (l - 1) * .5, 0.0))
for uw in ("cf", "gt", "bh"):
    rule(uw + ".uptime", uw + ".duration " + uw + ".period", "fraction", "simulators/timing.py:duration_over_cooldown_uptime_fraction", lambda d, p: minimum(1., d / p))
rule("cf.mean_dr_fraction", "cf.dr_pct cf.uptime", "fraction", "mathematical time-average; not damage-weighted", lambda dr, up: dr / 100 * up, "conditional_model")
rule("cl.damage_per_hit", "tower.damage cl.multiplier cl.enabled", "damage", "explicit effective CL multiplier; caller owns omitted composition", lambda d, m, e: d * m * e, "conditional_model")
rule("cl.expected_dps", "cl.damage_per_hit cl.quantity cl.chance_pct cl.eligible_hits_per_s", "damage/s", "qe/query_derived_composites.py:_ep_cl_dps; eligible hits supplied externally", lambda d, q, c, h: d * q * c / 100 * h, "ep_proxy_unverified")
rule("sl.coverage", "sl.quantity sl.angle", "fraction", "qe/query_derived_composites.py:_ep_sl_coverage", lambda q, a: minimum(1., q * a / 360), "geometry_proxy_unverified")
rule("sl.mean_multiplier", "sl.coverage sl.multiplier", "x", "qe/query_derived_composites.py:_ep_sl_final_bonus", lambda c, m: 1 + (m - 1) * c, "geometry_proxy_unverified")
rule("gt.mean_multiplier", "gt.effective_uptime gt.multiplier gt.enabled", "x", "uniform time-average; not coin-weighted", lambda u, m, enabled: 1 + enabled * u * (m - 1), "conditional_model")
rule("bh.mean_multiplier", "bh.effective_uptime bh.multiplier bh.enabled", "x", "uniform time-average; not kill-weighted", lambda u, m, enabled: 1 + enabled * u * (m - 1), "conditional_model")


def chrono_field_slow_cap(percent_points):
    """The Core module contract caps Chrono Field slow after all additions."""
    return minimum(90., percent_points)


def rounded_mvn_period(cooldown_total, weapon_count, offset):
    """Preserve the EP whole-second rounding convention for the configured sync."""
    period = cooldown_total / weapon_count + offset
    if isinstance(period, np.ndarray):
        lower = np.floor(period)
        half = np.abs(period - lower - 0.5) < 1e-9
        return np.rint(np.where(half, lower + 0.5, period))
    lower = math.floor(period)
    if abs(period - lower - 0.5) < 1e-9:
        period = lower + 0.5
    return float(round(period))


def mvn_period(gt, bh, dw, ge, be, de, enabled, offset):
    count = ge + be + de
    rounded = rounded_mvn_period(gt * ge + bh * be + dw * de, maximum(1., count), offset)
    effective = where((enabled > 0) & (count > 0), rounded, 0.)
    if np.any((enabled > 0) & (count > 0) & (effective <= 0)):
        raise ValueError("invalid MVN effective period")
    return effective


def package_clock_rate(reduction, chance, wave):
    # Explicit expected-value clock model; not a stochastic activation forecast.
    return 1 + reduction * chance / (100 * wave)


rule("mvn.period", "gt.period bh.period dw.period gt.enabled bh.enabled dw.enabled mvn.enabled mvn.offset", "s", "kb/modules/contracts/module-unique-runtime-semantics.md; explicit equipped offset, enabled UWs and EP rounding proxy", mvn_period, "ep_proxy_unverified")
rule("gcomp.mean_clock_rate", "gcomp.reduction package.chance_pct wave.seconds", "x", "mathematical expected clock advance; one package opportunity per supplied interval", package_clock_rate, "conditional_model")
rule("gt.effective_period", "gt.period gt.enabled mvn.period gcomp.mean_clock_rate", "s", "conditional deterministic mean-clock proxy; not a stochastic activation forecast", lambda p, e, m, g: where(e > 0, where(m > 0, m, p) / g, 0.), "conditional_model")
rule("bh.effective_period", "bh.period bh.enabled mvn.period gcomp.mean_clock_rate", "s", "conditional deterministic mean-clock proxy; not a stochastic activation forecast", lambda p, e, m, g: where(e > 0, where(m > 0, m, p) / g, 0.), "conditional_model")
rule("gt.effective_uptime", "gt.duration gt.effective_period", "fraction", "conditional deterministic period proxy", lambda d, p: where(p > 0, minimum(1., d / maximum(p, 1e-12)), 0.), "conditional_model")
rule("bh.effective_uptime", "bh.duration bh.effective_period", "fraction", "conditional deterministic period proxy", lambda d, p: where(p > 0, minimum(1., d / maximum(p, 1e-12)), 0.), "conditional_model")


def model():
    return Engine(INPUTS, RULES)
