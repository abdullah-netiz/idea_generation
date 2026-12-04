import json

from src.replay import decision_diff, format_diff, main


def _write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(r.model_dump_json() + "\n" for r in records), encoding="utf-8")


def _runs(make_record):
    a = [
        make_record(
            "orig", 1, agent="orchestrator", kind="decision", tool="state", output="retrieve"
        ),
        make_record("orig", 2, agent="kb", kind="tool_call", tool="search", output="[...]"),
        make_record("orig", 3, agent="orchestrator", kind="decision", tool="state", output="score"),
        make_record(
            "orig",
            4,
            agent="verdict",
            kind="decision",
            tool="final_verdict",
            output=json.dumps({"verdict": "GO"}),
        ),
    ]
    b = [
        make_record(
            "rep", 1, agent="orchestrator", kind="decision", tool="state", output="retrieve"
        ),
        make_record("rep", 2, agent="kb", kind="tool_call", tool="search", output="[changed]"),
        make_record("rep", 3, agent="orchestrator", kind="decision", tool="state", output="score"),
        make_record(
            "rep",
            4,
            agent="verdict",
            kind="decision",
            tool="final_verdict",
            output=json.dumps({"verdict": "PIVOT"}),
        ),
        make_record("rep", 5, agent="critic", kind="decision", tool="objection", output="accepted"),
    ]
    return a, b


def test_decision_diff(make_record):
    a, b = _runs(make_record)
    diffs = decision_diff(a, b)
    assert [(d["agent"], d["tool"], d["change"]) for d in diffs] == [
        ("verdict", "final_verdict", "changed"),
        ("critic", "objection", "only_in_b"),
    ]  # tool_call outputs are not decisions; identical decisions are not reported
    assert decision_diff(a, a) == []
    assert "No decision differences" in format_diff([], "x", "y")
    assert "[changed] verdict / final_verdict #0" in format_diff(diffs, "orig", "rep")


def test_cli_copy_and_diff(tmp_path, make_record, capsys):
    a, b = _runs(make_record)
    tdir = tmp_path / "traces"
    _write(tdir / "orig.jsonl", a)
    _write(tdir / "rep.jsonl", b)

    out = tmp_path / "out" / "copy.jsonl"
    assert main(["orig", "--trace-dir", str(tdir), "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == (tdir / "orig.jsonl").read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert "REPLAY_FILE=" in printed and str(out.resolve()) in printed

    assert main(["orig", "--trace-dir", str(tdir), "--diff", "rep"]) == 1
    printed = capsys.readouterr().out
    assert "2 decision difference(s)" in printed
    assert main(["orig", "--trace-dir", str(tdir), "--diff", "orig"]) == 0


def test_cli_missing_run(tmp_path, capsys):
    assert main(["missing", "--trace-dir", str(tmp_path)]) == 2
    assert main(["../bad", "--trace-dir", str(tmp_path)]) == 2
