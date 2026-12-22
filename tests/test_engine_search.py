import pytest

from ple_harness import engines


def top(query, n=5):
    return "\n".join(engines.search(query, n).split("\n")[1:n + 1])


@pytest.mark.parametrize("typed,meant", [
    ("volatge drop", "voltage drop"),
    ("diafragm shear", "diaphragm shear"),
    ("seismc base shear", "seismic base shear"),
    ("footing setlement", "footing settlement"),
    ("pipe presure loss", "pipe pressure loss"),
    ("beam deflecton", "beam deflection"),
])
def test_a_misspelled_query_finds_what_the_correct_one_finds(typed, meant):
    assert top(typed) == top(meant)


def test_the_correction_is_reported():
    assert "read 'diafragm' as 'diaphragm'" in engines.search("diafragm shear")


def test_exact_name_and_nonsense_still_behave():
    assert engines.search("diaphragm_shear_chord").startswith("diaphragm_shear_chord")
    assert engines.search("zzzz qqqq").startswith("nothing matches")
