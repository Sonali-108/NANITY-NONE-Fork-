"""The rescue round: which required files are missing, and what the model is told about them."""
from ple_harness.entry import missing_files, rescue_message
from test_empty_write import _Writable


def test_missing_and_empty_files_are_reported_present_ones_are_not(tmp_path):
    (tmp_path / "ok.xlsx").write_bytes(b"data")
    (tmp_path / "empty.md").write_bytes(b"")
    got = missing_files(_Writable(tmp_path), [str(tmp_path / "ok.xlsx"), str(tmp_path / "empty.md"), str(tmp_path / "gone.zip")])
    assert got == [str(tmp_path / "empty.md"), str(tmp_path / "gone.zip")]


def test_a_deliverable_folder_is_not_treated_as_a_missing_file(tmp_path):
    assert missing_files(_Writable(tmp_path), [str(tmp_path / "outdir") + "/"]) == []


def test_the_previous_reply_is_shown_so_the_model_does_not_repeat_it():
    m = rescue_message(["/o/a.xlsx"], "I will now extract the data.")
    assert "I will now extract the data." in m and "do not answer in text again" in m
    assert "previous attempt" not in rescue_message(["/o/a.xlsx"])


def test_rescue_message_names_every_file_and_asks_for_a_partial_version():
    m = rescue_message(["/o/a.xlsx", "/o/submission.zip"])
    assert "/o/a.xlsx" in m and "/o/submission.zip" in m
    assert "partial credit" in m and "scores 0" in m and "Start with a tool call" in m


from ple_harness.entry import file_hashes


def test_an_unreplaced_stub_counts_as_missing_until_it_is_overwritten(tmp_path):
    stub = tmp_path / "solution.py"
    stub.write_text("# TODO: replace me\n")
    r = _Writable(tmp_path)
    base = file_hashes(r, [str(stub)])
    assert list(base) == [str(stub)]
    assert missing_files(r, [str(stub)], base) == [str(stub)]          # exists, non-empty, but still the stub
    stub.write_text("print('real work')\n")
    assert missing_files(r, [str(stub)], base) == []
    assert missing_files(r, [str(stub)]) == []                          # without a baseline: the old behaviour


def test_the_rescue_message_calls_out_a_stub():
    m = rescue_message(["/o/solution.py", "/o/b.json"], stubs=("/o/solution.py",))
    assert "unmodified stub" in m and "/o/solution.py" in m
    assert "unmodified stub" not in rescue_message(["/o/b.json"])
