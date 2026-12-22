import pytest

from ple_harness.compare import compare_values
from ple_harness.tables import Row


@pytest.mark.parametrize("name,engine,raw", [
    ("Risk Category", "III", 3.0),
    ("Site Class", "D", 4.0),
    ("Seismic Design Category SDC", "D", 4.0),
    ("Site Class", 4.0, "D"),
])
def test_same_category_in_two_spellings_is_not_a_difference(name, engine, raw):
    assert compare_values("inputs", Row(name, engine), Row(name, raw), 0.01) is None


@pytest.mark.parametrize("name,engine,raw", [
    ("Risk Category", "III", 2.0),
    ("Site Class", "D", 3.0),
    ("Panel mark", "D", 4.0),
])
def test_real_or_unknown_mismatches_stay(name, engine, raw):
    assert compare_values("inputs", Row(name, engine), Row(name, raw), 0.01) is not None
