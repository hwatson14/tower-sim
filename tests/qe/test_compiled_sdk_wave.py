from pathlib import Path
import numpy as np
import pytest
from qe.compiled_sdk_wave import SDKWaveFormula,SDKEnemyCurves
from qe.compiled_complete_catalog import load_complete_rend_catalog
from qe.compiled_modules import ModuleTables
from qe.compiled_combat import build_combat_model
from qe.compiled_composition import ws
from qe.compiled_level_model import level

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def formula():
    return SDKWaveFormula.load(ROOT/'kb/enemies/tables/sdk-wave-profile-v4.0.0.json')


def test_pinned_probes_and_explicit_context(formula):
    assert formula.raw_values('health',22,1000,'campaign')==pytest.approx(1.489489442695971e44,rel=1e-12)
    assert formula.raw_values('health',23,1000,'campaign')==pytest.approx(1.787387331235165e47,rel=1e-12)
    assert formula.raw_values('attack',24,1000,'campaign')==pytest.approx(3.0515689152651636e32,rel=1e-12)
    assert formula.raw_values('health',23,500,'league')==pytest.approx(1.1646370910658628e48,rel=1e-12)
    assert formula.raw_values('attack',23,500,'league')==pytest.approx(8.119527840772951e30,rel=1e-12)
    assert formula.raw_values('health',17,1000,'testing')>formula.raw_values('health',17,1000,'league')
    with pytest.raises(ValueError):formula.raw_values('health',25,1,'campaign')
    with pytest.raises(ValueError):formula.raw_values('health',1,0,'campaign')
    with pytest.raises(ValueError):formula.raw_values('health',1,1,'auto')


def test_dense_provider_lookup_and_no_hidden_fallback(formula):
    c=SDKEnemyCurves(formula,max_wave=5000)
    assert len(c.columns)==24
    with pytest.raises(ValueError):c.column_id('Mythic')
    with pytest.raises(ValueError):c.lookup('health',0,5001,0)
    with pytest.raises(ValueError):c.lookup('health',0,500,1)
    t=SDKEnemyCurves(formula,max_wave=5000,tournament_context='league')
    x=SDKEnemyCurves(formula,max_wave=5000,tournament_context='testing')
    assert len(t.columns)==31
    for p,ctx in [(t,'league'),(x,'testing')]:
        assert p.lookup('health',p.column_id('Mythic'),500,0)==pytest.approx(formula.raw_values('health',23,500,ctx))
        assert p.lookup('attack',p.column_id('Legend'),300,0)==pytest.approx(formula.raw_values('attack',17,300,ctx))
    rng=np.random.default_rng(417);tier=rng.integers(1,25,1000);wave=rng.integers(1,5001,1000)
    np.testing.assert_allclose(c.lookup('health',tier-1,wave,0),formula.raw_values('health',tier,wave,'campaign'),rtol=1e-12)
    np.testing.assert_allclose(c.lookup('attack',tier-1,wave,0),formula.raw_values('attack',tier,wave,'campaign'),rtol=1e-12)


def test_complete_catalog_sdk_provider_graph(formula):
    cat=load_complete_rend_catalog(ROOT/'kb/global-rules/tables')
    tables=ModuleTables.load(ROOT/'kb/modules/tables/compiled-module-mechanics-v1.8.4.json')
    curves=SDKEnemyCurves(formula,max_wave=5000,tournament_context='league')
    e=build_combat_model(cat,tables,curves)
    assert e.rules['enemy.base_health'].status=='sdk_model_parity_not_game_certified'
    assert 'league' in e.rules['enemy.base_health'].source
    outputs=['wave.attack','wave.health','enemy.base_health','enemy.base_attack','enemy.max_health']
    required=set(e._order(outputs))&e.inputs.keys()
    state={k:1. if e.inputs[k].unit=='wave' or (e.inputs[k].unit=='x' and not any(v in k for v in ('additive','substat','.roll.'))) else 0. for k in required}
    state.update({'enemy.column_id':curves.column_id('Mythic'),'wave.target_display':500})
    s=e.compile(state,outputs)
    a=s.calculate()
    assert a['enemy.base_health']==pytest.approx(formula.raw_values('health',23,500,'league'))
    assert a['enemy.base_attack']==pytest.approx(formula.raw_values('attack',23,500,'league'))
    n=1000;rng=np.random.default_rng(33)
    changes={'wave.target_display':rng.integers(1,5001,n),'enemy.column_id':rng.integers(0,31,n)}
    b=s.batch(changes)
    for i in range(n):
        delta={k:v[i] for k,v in changes.items()}
        f=s.calculate_full(delta)
        assert s.calculate(delta)==f
        for k,v in f.items():assert b[k][i]==pytest.approx(v)


def test_rend_replay_pins_actual_league_and_requires_effective_waves(formula):
    curves = SDKEnemyCurves(formula, max_wave=600, tournament_context='league')
    run = {'runType': 'tournament', 'tier': '23+', 'wave': '550', 'league': 'Mythic'}
    result = curves.replay_rend_tournament(run, health_wave=500, attack_wave=499)
    assert result['league'] == 'Mythic'
    assert result['recorded_display_wave'] == 550
    assert result['enemy_waves'] == {'health': 500, 'attack': 499}
    assert result['base_stats']['health'] == pytest.approx(1.1646370910658628e48)
    assert result['base_stats']['attack'] == pytest.approx(formula.raw_values('attack', 23, 499, 'league'))
    assert result['observations'] == {}

    with pytest.raises(ValueError, match='actual-league'):
        SDKEnemyCurves(formula, max_wave=600, tournament_context='testing').replay_rend_tournament(
            run, health_wave=500, attack_wave=500,
        )
    with pytest.raises(ValueError, match='stated league'):
        curves.replay_rend_tournament(run | {'league': 'Legend'}, health_wave=500, attack_wave=500)
    with pytest.raises(ValueError, match='recorded Rend tournament run'):
        curves.replay_rend_tournament(run | {'runType': 'farming'}, health_wave=500, attack_wave=500)
    with pytest.raises(ValueError, match='health wave'):
        curves.replay_rend_tournament(run, health_wave=551, attack_wave=500)


def test_rend_replay_compares_only_supplied_observations_at_display_precision(formula):
    curves = SDKEnemyCurves(formula, max_wave=500, tournament_context='league')
    run = {'runType': 'tournament', 'tier': '23+', 'wave': '500'}
    observations = {'health': {'displayed': 1.16e48, 'resolution': 1e46},
                    'attack': {'displayed': 8.12e30, 'resolution': 1e28}}
    result = curves.replay_rend_tournament(run, health_wave=500, attack_wave=500, observations=observations)
    assert all(check['matches_display_precision'] for check in result['observations'].values())
    observations['health']['displayed'] = 1.15e48
    result = curves.replay_rend_tournament(run, health_wave=500, attack_wave=500, observations=observations)
    assert not result['observations']['health']['matches_display_precision']
