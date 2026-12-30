import numpy as np
import pytest
from qe.compiled_engine import Engine, Input, Rule, ladder_rule
from qe.compiled_mechanics import model


STATE = {"tower.hp": 1e12, "tower.regen": 2e9, "wall.ratio_pct": 250,
         "wall.multiplier": 1.5, "wall.fortification": 4, "wall.regen_pct": 180,
         "tower.thorns_pct": 99, "wall.thorns_level": 15, "cf.dr_level": 30,
         "cf.dr_unlocked": 1, "cf.duration": 40, "cf.period": 60,
         "tower.damage": 1e9, "cl.multiplier": 120, "cl.quantity": 5,
         "cl.chance_pct": 20, "cl.enabled": 1, "cl.eligible_hits_per_s": 30,
         "sl.quantity": 4, "sl.angle": 50, "sl.multiplier": 30,
         "gt.duration": 45, "gt.period": 70, "bh.duration": 40, "bh.period": 50,
         "gt.multiplier": 20, "bh.multiplier": 10, "dw.period": 90,
         "gt.enabled": 1, "bh.enabled": 1, "dw.enabled": 1, "mvn.enabled": 0,
         "mvn.offset": 0, "gcomp.reduction": 0, "package.chance_pct": 80,
         "wave.seconds": 30}


def test_arithmetic_anchors():
    s = model().compile(STATE)
    r = s.calculate()
    assert r["wall.hp_pre_fort"] == 3.75e12
    assert r["wall.hp_final"] == 15e12
    assert r["wall.regen"] == 3.6e9
    assert r["wall.thorns_pct"] == pytest.approx(14.85)
    assert r["cf.dr_pct"] == 25
    assert r["cf.mean_dr_fraction"] == pytest.approx(1/6)
    assert r["cl.damage_per_hit"] == 120e9
    assert r["cl.expected_dps"] == 3.6e12
    assert r["sl.coverage"] == pytest.approx(5/9)
    assert r["gt.mean_multiplier"] == pytest.approx(1+45/70*19)


def test_incremental_and_batch_against_full_rebuild():
    e = model()
    s = e.compile(STATE)
    rng = np.random.default_rng(20261207)
    changes = {"tower.hp": rng.uniform(1e10, 1e13, 200), "cf.dr_level": rng.integers(0, 31, 200),
               "cl.multiplier": rng.uniform(1, 200, 200), "bh.duration": rng.uniform(0, 100, 200)}
    b = s.batch(changes)
    for i in range(200):
        delta = {k: v[i] for k, v in changes.items()}
        full = e.compile(STATE | delta).calculate()
        assert s.calculate(delta) == full == s.calculate_full(delta)
        for k in full:
            assert b[k][i] == pytest.approx(full[k])
    assert s.calculate() == e.compile(STATE).calculate()


def test_dependencies_and_isolation():
    s = model().compile(STATE)
    assert s.explain("cl.expected_dps", {"cl.multiplier": 130})["recalculated_rules"] == 2
    assert s.explain("wall.regen", {"cl.multiplier": 130})["recalculated_rules"] == 2
    assert s.calculate({"cl.enabled": 0})["cl.expected_dps"] == 0
    assert s.calculate({"cf.dr_unlocked": 0})["cf.dr_pct"] == 0
    assert s.calculate({"bh.duration": 80})["bh.uptime"] == 1
    assert s.calculate()["cl.expected_dps"] == 3.6e12
    narrow = model().compile({"tower.regen": 50, "wall.regen_pct": 200}, ["wall.regen"])
    assert narrow.calculate() == {"wall.regen": 100}
    assert narrow.calculate({"cl.multiplier": 120}) == {"wall.regen": 100}
    assert narrow.explain("wall.regen", {"cl.multiplier": 130})["recalculated_rules"] == 0


@pytest.mark.parametrize("changes", [{"cf.dr_level": 31}, {"cl.quantity": 1.5}, {"gt.period": 0}, {"tower.hp": float('nan')}, {"cl.enabled": 2}])
def test_invalid_inputs(changes):
    with pytest.raises(ValueError):
        model().compile(STATE).calculate(changes)


def test_invalid_graphs_and_batches():
    with pytest.raises(ValueError):
        Engine({}, {"a": Rule(("a",), lambda a: a, "x", "fixture")})
    with pytest.raises(ValueError):
        Engine({}, {"a": Rule(("missing",), lambda a: a, "x", "fixture")})
    s = model().compile(STATE)
    with pytest.raises(ValueError):
        s.batch({"cl.multiplier": [1,2], "cl.quantity": [1,2,3]})
    with pytest.raises(KeyError):
        s.calculate({"unknown": 1})
    with pytest.raises(ValueError):
        model().compile({})
    with pytest.raises(ValueError):
        s.batch({"cl.quantity": [1,1.5]})


def test_catalog_ladder_is_immutable_and_bounded():
    values = [10, 20, 50]
    e = Engine({"level": Input("level", integer=True)}, {"cost": ladder_rule("level", values, "stones", "synthetic fixture")})
    s = e.compile({"level": 1})
    values[1] = 999
    assert s.calculate() == {"cost": 20}
    np.testing.assert_array_equal(s.batch({"level": [0, 2]})["cost"], [10, 50])
    with pytest.raises(ValueError):
        s.calculate({"level": 3})


def test_timing_interactions():
    s = model().compile(STATE)
    changes = {"mvn.enabled": 1, "mvn.offset": -10, "gcomp.reduction": 15}
    r = s.calculate(changes)
    assert r["mvn.period"] == 60
    assert r["gcomp.mean_clock_rate"] == pytest.approx(1.4)
    assert r["gt.effective_period"] == pytest.approx(60/1.4)
    assert r["gt.effective_uptime"] == 1
    assert r["bh.effective_uptime"] == pytest.approx(40*1.4/60)
    assert s.calculate(changes | {"dw.enabled": 0})["mvn.period"] == 50
    assert s.calculate(changes | {"gt.enabled": 0})["gt.effective_uptime"] == 0
    assert s.calculate(changes | {"gt.enabled": 0})["gt.mean_multiplier"] == 1
    assert s.calculate() ["gt.effective_period"] == 70
    b = s.batch({"mvn.enabled": [0, 1, 1], "mvn.offset": [0, -10, 5]})
    np.testing.assert_array_equal(b["gt.effective_period"], [70, 60, 75])


def test_mvn_near_half_rounding_preserves_scalar_and_batch_parity():
    session = model().compile(STATE, ['mvn.period'])
    offsets = [-9.5 - 5e-10, -8.5 + 5e-10, -9.5 + 2e-9]
    common = {'mvn.enabled': 1}
    expected = [60, 62, 61]
    assert [session.calculate(common | {'mvn.offset': offset})['mvn.period'] for offset in offsets] == expected
    np.testing.assert_array_equal(session.batch(common | {'mvn.offset': offsets})['mvn.period'], expected)
