"""End to end: RAW leaves the required file missing, the first rescue round answers in text, the second one writes it."""
import asyncio
import json

import test_remote_serve as t
from test_remote_serve import R, ScriptedClient, run_session, tables


def test_rescue_writes_the_missing_file_and_is_told_about_its_previous_reply(tmp_path, monkeypatch):
    work = tmp_path / "container_app"
    work.mkdir()
    report = work / "out" / "report.txt"
    (work / "brief.txt").write_text("Put the result in out/report.txt")
    plan = {"requirements": ["a report"], "input_files": [{"path": str(work / "brief.txt"), "holds": "the brief"}],
            "deliverables": [str(report)], "steps": ["Read the brief."]}
    client = ScriptedClient(
        plan=[R(calls=[("bash", {"command": "cat brief.txt"})]), R(json.dumps(plan))],
        raw=[R(tables(note="No numeric inputs or results extracted yet."))],            # RAW gives up and writes nothing
        rescue=[R("I will now extract the data."),                                      # round 1: text only
                R(calls=[("write_file", {"path": str(report), "content": "partial report"})]),
                R("done")])                                                              # round 2: writes, then replies
    monkeypatch.setattr(t, "ROLES", t.ROLES + (("You are an engineer finishing a deliverable package", "rescue"),))
    monkeypatch.setenv("MODEL_NAME", "fake")
    monkeypatch.setenv("PLE_MODE", "plan")
    monkeypatch.setattr(t.serve, "make_client", lambda cfg, remote: (setattr(client, "on_usage", remote.usage), client)[1])

    seen = asyncio.run(run_session("Do the task. Read brief.txt.", str(work)))

    assert seen["error"] is None and seen["done"], seen
    assert report.read_text() == "partial report"
    rescue_calls = [c for c in client.calls if c["role"] == "rescue"]
    assert len(rescue_calls) == 3
    assert "previous attempt" not in rescue_calls[0]["first"]
    assert "I will now extract the data." in rescue_calls[2]["first"]                   # round 2 saw round 1's reply


def test_a_stub_left_in_place_triggers_the_rescue(tmp_path, monkeypatch):
    work = tmp_path / "container_app"
    (work / "out").mkdir(parents=True)
    sol = work / "out" / "solution.py"
    sol.write_text("# stub: replace me\n")
    (work / "brief.txt").write_text("Replace out/solution.py")
    plan = {"requirements": ["a solution"], "input_files": [{"path": str(work / "brief.txt"), "holds": "the brief"}],
            "deliverables": [str(sol)], "steps": ["Read the brief."]}
    client = ScriptedClient(
        plan=[R(calls=[("bash", {"command": "cat brief.txt"})]), R(json.dumps(plan))],
        raw=[R(tables(note="Nothing done."))],
        rescue=[R(calls=[("write_file", {"path": str(sol), "content": "print('real')\n"})]), R("done")])
    monkeypatch.setattr(t, "ROLES", t.ROLES + (("You are an engineer finishing a deliverable package", "rescue"),))
    monkeypatch.setenv("MODEL_NAME", "fake")
    monkeypatch.setenv("PLE_MODE", "plan")
    monkeypatch.setattr(t.serve, "make_client", lambda cfg, remote: (setattr(client, "on_usage", remote.usage), client)[1])

    seen = asyncio.run(run_session("Do the task. Read brief.txt.", str(work)))

    assert seen["error"] is None and seen["done"], seen
    assert sol.read_text() == "print('real')\n"
    rescue_calls = [c for c in client.calls if c["role"] == "rescue"]
    assert rescue_calls and "unmodified stub" in rescue_calls[0]["first"]
