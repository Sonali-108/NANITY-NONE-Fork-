"""Edge cases of the simulation, geotechnical and site calculators (the worked examples are run by test_library.py)."""
import math

import pytest

from ple_harness.engines import call, search, value


def test_a_source_inside_its_own_building_is_not_shielded_by_it():
    b = {"id": "H1", "polygon": [[-10, -10], [10, -10], [10, 10], [-10, 10]], "height": 12}
    own = call("noise_point_sources", {"sources": [[0, 0, 12, 100, "H1"]], "receiver": [100, 0, 1.5], "blockers": [b]})
    other = call("noise_point_sources", {"sources": [[0, 0, 12, 100]], "receiver": [100, 0, 1.5], "blockers": [b]})
    assert own["outputs"]["per_source"][0]["blocked_by"] == []
    assert other["outputs"]["per_source"][0]["blocked_by"] == ["H1"]       # the ray dips below the roof inside the footprint
    assert own["value"] - other["value"] == pytest.approx(10.0)


def test_a_ray_over_the_berm_is_not_blocked_and_one_through_it_is():
    berm = {"id": "B", "polygon": [[40, -5], [50, -5], [50, 5], [40, 5]], "height": 5}
    high = call("noise_point_sources", {"sources": [[0, 0, 20, 100]], "receiver": [100, 0, 1.5], "blockers": [berm]})
    low = call("noise_point_sources", {"sources": [[0, 0, 2, 100]], "receiver": [100, 0, 1.5], "blockers": [berm]})
    assert high["outputs"]["per_source"][0]["blocked_by"] == [] and low["outputs"]["per_source"][0]["blocked_by"] == ["B"]
    assert high["value"] - low["value"] == pytest.approx(10 - 20 * math.log10(math.dist((0, 0, 20), (100, 0, 1.5)) / math.dist((0, 0, 2), (100, 0, 1.5))),
                                                         abs=1e-3)


def test_two_equal_sources_add_three_db():
    one = value("noise_point_sources", sources=[[0, 0, 2, 90]], receiver=[50, 0, 1.5])
    two = value("noise_point_sources", sources=[[0, 0, 2, 90], [0, 0, 2, 90]], receiver=[50, 0, 1.5])
    assert two - one == pytest.approx(10 * math.log10(2))


def test_path_errors_and_straight_lines():
    assert value("shortest_path_obstacles", start=[0, 0], goal=[10, 0], obstacles=[]) == pytest.approx(10)
    assert "inside an obstacle" in call("shortest_path_obstacles", {"start": [5, 0], "goal": [10, 0],
                                                                    "obstacles": [[[4, -1], [6, -1], [6, 1], [4, 1]]]})["error"]
    wall = [[4, -100], [6, -100], [6, 100], [4, 100]]
    assert value("shortest_path_obstacles", start=[0, 0], goal=[10, 0], obstacles=[wall]) == pytest.approx(2 * math.hypot(4, 100) + 2)


def test_grid_convergence_rejects_oscillation_and_divergence():
    assert "monotonically" in call("grid_convergence_index", {"f_fine": 1.0, "f_medium": 1.2, "f_coarse": 1.1})["error"]
    assert "diverging" in call("grid_convergence_index", {"f_fine": 1.0, "f_medium": 1.1, "f_coarse": 1.15})["error"]


def test_frost_units_and_pier_pattern():
    f = value("frost_depth_stefan", freezing_index=1000, units="F", k_w_mk=1.5, gamma_d=1700, w_pct=15)
    c = value("frost_depth_stefan", freezing_index=1000 * 5 / 9, units="C", k_w_mk=1.5, gamma_d=1700, w_pct=15)
    assert f == pytest.approx(c)
    sq = value("aggregate_pier_composite", d_pier_m=0.6, spacing_m=1.8, n_ratio=5, sigma_kpa=200)
    tri = value("aggregate_pier_composite", d_pier_m=0.6, spacing_m=1.8, n_ratio=5, sigma_kpa=200, pattern="triangular")
    assert tri / sq == pytest.approx(1 / (math.sqrt(3) / 2))


def test_sim_calculators_agree_with_each_other():
    ds = value("fire_characteristic_diameter", q_kw=1000)
    assert value("plume_resolution_index", q_kw=1000, dx_m=0.1) == pytest.approx(ds / 0.1)
    hot = value("fire_characteristic_diameter", q_kw=1000, rho=0.99, t_inf_k=313.15)
    assert hot > ds                                                      # hot thin desert air lengthens the plume scale
    dt = value("courant_timestep", u=3, dx=0.1, c_max=0.9)
    assert value("courant_number", u=3, dt=dt, dx=0.1) == pytest.approx(0.9)


def test_plain_questions_find_the_new_calculators():
    assert "plume_resolution_index" in search("plume resolution index mesh")
    assert "compaction_test_summary" in search("fill compaction field density acceptance")
    assert "noise_point_sources" in search("noise at a receiver from equipment")
