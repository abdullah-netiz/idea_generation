import hashlib
from pathlib import Path

import pytest

from src.registry import diff_snapshots, parse_version, scan_dir, snapshot


@pytest.fixture
def reg_dirs(tmp_path, monkeypatch):
    prompts = tmp_path / "prompts"
    rubrics = tmp_path / "rubrics"
    (prompts / "debate").mkdir(parents=True)
    rubrics.mkdir()
    (prompts / "skeptic_v2.md").write_text("You are the skeptic.\n", encoding="utf-8")
    (prompts / "debate" / "judge.yaml").write_text("version: 3\ntext: judge\n", encoding="utf-8")
    (prompts / ".hidden").write_text("ignored", encoding="utf-8")
    (rubrics / "demand_pain.yaml").write_text("version: '1.2'\nanchors: {}\n", encoding="utf-8")
    (rubrics / "VERSION").write_text("r1\n", encoding="utf-8")
    monkeypatch.setenv("PROMPTS_DIR", str(prompts))
    monkeypatch.setenv("RUBRICS_DIR", str(rubrics))
    monkeypatch.setenv("GIT_SHA", "abc1234")
    return prompts, rubrics


def test_parse_version():
    assert parse_version(Path("a.yaml"), b"version: 4\n") == "4"
    assert parse_version(Path("skeptic_v2.md"), b"x") == "v2"
    assert parse_version(Path("score.v1.3.txt"), b"x") == "v1.3"
    assert parse_version(Path("dev_tools.md"), b"x") is None
    assert parse_version(Path("bad.yaml"), b"key: [unclosed") is None
    assert parse_version(Path("VERSION"), b"r7\n") == "r7"


def test_scan_hashes_and_versions(reg_dirs):
    prompts, _ = reg_dirs
    entries = scan_dir("prompts", prompts)
    by_path = {e["path"]: e for e in entries}
    assert set(by_path) == {"prompts/skeptic_v2.md", "prompts/debate/judge.yaml"}
    content = (prompts / "skeptic_v2.md").read_bytes()
    assert by_path["prompts/skeptic_v2.md"]["sha256"] == hashlib.sha256(content).hexdigest()
    assert by_path["prompts/skeptic_v2.md"]["version"] == "v2"
    assert by_path["prompts/debate/judge.yaml"]["version"] == "3"


def test_snapshot_and_diff_pure(reg_dirs):
    prompts, rubrics = reg_dirs
    roots = {"prompts": prompts, "rubrics": rubrics}
    a = snapshot(roots, git_sha="s1")
    assert a["rubric_set_version"] == "r1"
    (rubrics / "demand_pain.yaml").write_text("version: '1.3'\nanchors: {}\n", encoding="utf-8")
    (prompts / "skeptic_v2.md").unlink()
    (prompts / "new_v1.md").write_text("new", encoding="utf-8")
    b = snapshot(roots, git_sha="s2")
    d = diff_snapshots(a, b)
    assert [c["path"] for c in d["changed"]] == ["rubrics/demand_pain.yaml"]
    assert d["changed"][0]["from_version"] == "1.2" and d["changed"][0]["to_version"] == "1.3"
    assert [x["path"] for x in d["added"]] == ["prompts/new_v1.md"]
    assert [x["path"] for x in d["removed"]] == ["prompts/skeptic_v2.md"]
    assert d["unchanged"] == 2  # judge.yaml + VERSION


def test_registry_endpoints(client, reg_dirs):
    _, rubrics = reg_dirs
    reg = client.get("/registry").json()
    assert reg["git_sha"] == "abc1234"
    assert reg["rubric_set_version"] == "r1"
    assert reg["n_files"] == 4

    assert client.post("/registry/snapshot").json()["rubric_set_version"] == "r1"
    (rubrics / "VERSION").write_text("r2\n", encoding="utf-8")
    (rubrics / "demand_pain.yaml").write_text("version: 2\n", encoding="utf-8")
    client.post("/registry/snapshot")
    assert client.get("/registry").json()["snapshots"] == ["r1", "r2"]

    d = client.get("/registry/diff", params={"from": "r1", "to": "r2"}).json()
    assert {c["path"] for c in d["changed"]} == {"rubrics/VERSION", "rubrics/demand_pain.yaml"}
    assert d["from"]["rubric_set_version"] == "r1"
    cur = client.get("/registry/diff", params={"from": "r2"}).json()  # to defaults to current
    assert cur["changed"] == []
    assert client.get("/registry/diff", params={"from": "r9"}).status_code == 404
