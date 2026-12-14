"""A planned output path that disagrees with the task text is snapped to the path the task states."""
from ple_harness.entry import snap_deliverables

TASK = ("write your deliverable to `/filesystem/final_batch4__structural_task5__blind/output/submission.zip`. "
        "The project documents are under /filesystem/final_batch4__structural_task5__blind/ (read task.md first).")


def test_a_doubled_folder_is_snapped_to_the_stated_path():
    got = snap_deliverables(["filesystem/final_batch4__structural_task5__blind/output/submission.zip"], TASK)
    assert got == ["/filesystem/final_batch4__structural_task5__blind/output/submission.zip"]


def test_a_missing_root_is_snapped():
    t = "Write /workspace/output/solution.py and nothing else."
    assert snap_deliverables(["/output/solution.py"], t) == ["/workspace/output/solution.py"]


def test_a_correct_path_and_unknown_names_are_left_alone():
    assert snap_deliverables(["/filesystem/final_batch4__structural_task5__blind/output/submission.zip"], TASK) == \
        ["/filesystem/final_batch4__structural_task5__blind/output/submission.zip"]
    assert snap_deliverables(["notes/extra.md"], TASK) == ["notes/extra.md"]      # the task never names it: not touched


def test_ambiguity_picks_the_longest_shared_tail_or_nothing():
    t = "Inputs: /data/a/out.csv and /data/b/out.csv."
    assert snap_deliverables(["b/out.csv"], t) == ["/data/b/out.csv"]
    assert snap_deliverables(["out.csv"], t) == ["out.csv"]                       # no way to tell which: unchanged


from ple_harness.entry import stated_outputs


def test_the_stated_deliverable_is_found():
    assert stated_outputs(TASK) == ["/filesystem/final_batch4__structural_task5__blind/output/submission.zip"]


def test_paths_without_the_trigger_words_are_not_added():
    assert stated_outputs("Read /filesystem/p/inputs/a.xlsx and /filesystem/p/inputs/b.pdf first.") == []
    assert stated_outputs("Your deliverable is a script.") == []
