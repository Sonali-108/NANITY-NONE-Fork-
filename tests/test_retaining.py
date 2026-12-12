"""Wall embedment and two-mesh Richardson: closed-form cases and equilibrium checks."""
import pytest

from ple_harness.engines import call, search

SAND = {"h": 3, "phi_deg": 30, "gamma": 18}


def test_cantilever_closed_form_and_scaling():
    r = call("cantilever_wall_embedment", SAND)["outputs"]
    assert r["d_theoretical"] == pytest.approx(3 / (9 ** (1 / 3) - 1))
    assert r["zero_shear_depth"] == pytest.approx(1.5)
    assert r["max_moment"] == pytest.approx(60.75)
    double = call("cantilever_wall_embedment", {**SAND, "h": 6})["outputs"]
    assert double["d_theoretical"] == pytest.approx(2 * r["d_theoretical"])
    assert double["max_moment"] == pytest.approx(8 * r["max_moment"])


def test_surcharge_and_safety_factor_deepen_the_wall():
    base = call("cantilever_wall_embedment", SAND)["value"]
    assert call("cantilever_wall_embedment", {**SAND, "surcharge": 10})["value"] > base
    both = call("cantilever_wall_embedment", {**SAND, "fs_passive": 1.5})
    assert both["value"] > base and "both" in both["warnings"][0]


def test_anchored_wall_is_in_equilibrium_and_shallower_than_cantilever():
    args = {"h": 6, "phi_deg": 30, "gamma": 18, "anchor_depth": 1, "surcharge": 10}
    r = call("anchored_wall_embedment", args)["outputs"]
    d, t = r["d_theoretical"], r["anchor_force"]
    total = 6 + d
    pa, pp = 18 * total ** 2 / 6 + 10 * total / 3, 3 * 18 * d ** 2 / 2
    assert pa - pp - t == pytest.approx(0, abs=1e-8)
    about_top = 18 * total ** 3 / 9 + 10 * total ** 2 / 6 - pp * (6 + 2 * d / 3) - t * 1
    assert about_top == pytest.approx(0, abs=1e-6)
    assert d < call("cantilever_wall_embedment", {"h": 6, "phi_deg": 30, "gamma": 18, "surcharge": 10})["outputs"]["d_theoretical"]


def test_bad_inputs_are_errors():
    assert "error" in call("cantilever_wall_embedment", {**SAND, "fs_passive": 20})
    assert "error" in call("anchored_wall_embedment", {**SAND, "anchor_depth": 3})
    assert "error" in call("richardson_extrapolation", {"f_fine": 1, "f_coarse": 2, "r": 1})


def test_search_finds_them():
    assert "cantilever_wall_embedment" in search("cantilever sheet pile embedment")
    assert "richardson_extrapolation" in search("richardson extrapolation two meshes")
