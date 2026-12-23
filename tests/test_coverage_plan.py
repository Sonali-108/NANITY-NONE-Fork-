"""Search quality, basis kinds, logging, try-it, chains and the guard rails of the generic solvers."""
import json
import sys
from pathlib import Path

import pytest

from ple_harness import engines
from ple_harness.compare import basis_kind, basis_report
from ple_harness.engines import call, chain, tryit, value
from ple_harness.engines.tools import EngineTools
from ple_harness.tables import Row

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from search_eval import evaluate  # noqa: E402

BEAM = {"span": "6 m", "load.beam": "12 kN/m", "material.modulus": "200 GPa", "section.inertia": "8.0e-5 m^4"}


def test_search_set():
    r = evaluate()
    assert r["queries"] >= 100 and r["top5"] >= 0.97 and r["top1"] >= 0.9 and r["false_match"] == 0, r["misses"]


@pytest.mark.parametrize("query,wrong", [("arc flash", "clash"), ("crane capacity", "range")])
def test_real_words_are_not_rewritten(query, wrong):
    assert f"as '{wrong}'" not in engines.search(query)


def test_search_filters_and_batch():
    assert engines.search("electrical: arc flash").count("arc_flash_lee") >= 1
    out = engines.search("arc flash; water hammer")
    assert "== arc flash ==" in out and "water_hammer" in out


def test_try_runs_every_case_and_flags_the_range():
    out, trials = tryit.try_search("beam deflection", BEAM, "5-20 mm")
    flags = {t["calculator"]: t["flag"] for t in trials if t.get("ran")}
    assert flags["beam_formulas (ss_udl)"] == "within expected", out
    assert flags["beam_formulas (fixed_udl)"] == "below expected"
    assert flags["beam_formulas (cant_udl)"] == "above expected"


def test_try_rejects_bare_numbers_and_missing_range():
    out, _ = tryit.try_search("beam deflection", {**BEAM, "span": 6}, "5-20 mm")
    assert "needs a unit" in out
    assert tryit.try_search("beam deflection", BEAM, "")[0].startswith("ERROR")


def test_chain_to_pump_power():
    have = ["flow.design", "pipe.diameter", "pipe.length", "pipe.roughness", "pump.efficiency", "fluid.viscosity",
            "fluid.temperature"]
    r = chain.find_chain("pump.power", have)
    assert [n for n, _ in r["steps"]] == ["water_properties", "pipe_pressure_drop", "head_from_pressure", "pump_power"]
    assert r["missing"] == []
    assert "no declared calculator" in chain.render("nothing.here")


def test_every_declared_quantity_names_a_real_input():
    for name, decl in chain.QUANTITIES.items():
        inputs = {i.name for i in engines.REGISTRY[name].inputs}
        assert set(decl.inputs) <= inputs, name


@pytest.mark.parametrize("basis,kind", [
    ("beam_formulas", "calc"), ("lookup: table 26.6-1", "lookup"), ("read from drawing S-101", "lookup"),
    ("count: fixtures", "count"), ("hand: w*L^2/8", "python"), ("judgement: disposition", "judgement"),
    ("calc: no_such_calculator", "unknown"), ("", "unknown")])
def test_basis_kind(basis, kind):
    assert basis_kind(basis) == kind


def test_only_computations_are_gaps():
    rows = [Row(quantity=q, value=1, unit="", basis=b) for q, b in (("a", "lookup: x"), ("b", "hand: 2*3"), ("c", "pump_power"))]
    assert basis_report(rows)["unbacked_computations"] == ["b"]


def test_tool_log(tmp_path, monkeypatch):
    path = tmp_path / "engine.jsonl"
    monkeypatch.setenv("PLE_ENGINE_LOG", str(path))
    t = EngineTools()
    t.run("engine_search", {"query": "arc flash"})
    t.run("engine_call", {"name": "solve_equation", "args_json": '{"expression": "x-1", "lo": 0, "hi": 2}'})
    t.run("engine_try", {"want": "beam deflection", "values_json": json.dumps(BEAM), "expect": "5-20 mm"})
    t.run("engine_chain", {"want": "pump.power"})
    events = [json.loads(line) for line in path.read_text().splitlines()]
    assert [e["event"] for e in events] == ["search", "call", "try", "chain"]
    assert "arc_flash_lee" in events[0]["names"] and events[1]["ok"]


@pytest.mark.parametrize("expression", ["__import__('os')", "x.__class__", "[1][0]", "open('a')", "(lambda: 1)()", "10**10**10"])
def test_expressions_cannot_run_code_or_hang(expression):
    assert "error" in call("solve_equation", {"expression": expression, "lo": 0, "hi": 1})
    assert "error" in call("unit_checked_expression", {"expression": expression, "variables": [], "to_unit": "m"})


def test_solvers_refuse_bad_problems():
    assert "error" in call("solve_equation", {"expression": "1/x", "lo": -1, "hi": 2})      # a jump, not a root
    assert "error" in call("solve_linear_system", {"a": [[1, 1], [2, 2]], "b": [1, 2]})
    assert "error" in call("design_search", {"choices": [["p", [["a", {"d": 1}]]]], "cost": "p_d", "constraints": [["c", "p_d-2"]]})


def test_rigid_diaphragm_torsion_is_in_equilibrium():
    walls = [["a", "y", 2, 0, 0], ["b", "y", 1, 12, 0], ["c", "x", 1, 0, 0], ["d", "x", 1, 0, 8]]
    out = call("rigid_diaphragm_distribution", {"walls": walls, "force": [0, 90], "load_point": [6, 4]})["outputs"]
    f, cr = out["wall_forces"], out["centre_of_rigidity"]
    assert f["a"] + f["b"] == pytest.approx(90) and f["c"] + f["d"] == pytest.approx(0)
    assert 12 * f["b"] - 8 * f["d"] == pytest.approx(90 * 6)      # moments about the origin
    assert cr == pytest.approx([4, 4])


def test_working_days_skip_weekends_and_holidays():
    assert value("date_calc", start="2026-12-24", add_days=2, working=True, holidays=["2026-12-25"]) == "2026-12-29"


def test_every_new_calculator_can_be_found_by_its_aliases():
    from ple_harness.engines.core import rank
    from ple_harness.engines.library._k import NAMES
    lost = []
    for name in NAMES:
        c = engines.REGISTRY[name]
        queries = [c.title] + [" ".join(c.aliases)]
        if not any(name in [n for _, n, _ in rank(q)[0][:5]] for q in queries):
            lost.append(name)
    assert not lost, lost
