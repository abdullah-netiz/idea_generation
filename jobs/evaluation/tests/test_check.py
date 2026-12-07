import json
import os

from src.check import main


def _write(path, accuracy, fg_rate, mtime=None):
    path.write_text(json.dumps({"accuracy": accuracy, "false_go_rate": fg_rate}), encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def test_no_results_fails(tmp_path, capsys):
    assert main(["--results-dir", str(tmp_path)]) == 1
    assert "no eval" in capsys.readouterr().out


def test_no_baseline_warns_and_passes(tmp_path, capsys):
    _write(tmp_path / "eval-abc.json", 0.5, 0.2)
    assert main(["--results-dir", str(tmp_path)]) == 0
    assert "WARNING" in capsys.readouterr().out


def test_gate_uses_latest_result(tmp_path, capsys):
    _write(tmp_path / "baseline.json", 0.70, 0.10)
    _write(tmp_path / "eval-old.json", 0.20, 0.90, mtime=1_000_000)
    _write(tmp_path / "eval-new.json", 0.68, 0.05, mtime=2_000_000)
    assert main(["--results-dir", str(tmp_path)]) == 0
    assert "PASS" in capsys.readouterr().out

    _write(tmp_path / "eval-newest.json", 0.60, 0.05, mtime=3_000_000)
    assert main(["--results-dir", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "eval-newest.json" in out and "FAIL accuracy dropped" in out


def test_false_go_rise_fails(tmp_path):
    _write(tmp_path / "baseline.json", 0.70, 0.10)
    _write(tmp_path / "eval-x.json", 0.75, 0.15)
    assert main(["--results-dir", str(tmp_path)]) == 1
