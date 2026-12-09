import json

import httpx
import pytest
import respx
from src.run import main, parse_verdict, pick_label, run_eval

TARGET = "http://target.test/runs/validate?sync=true"
KB = "http://kb.test"
OPS = "http://ops.test"
PROFILE = {
    "user_id": "eval_user",
    "skills": ["python"],
    "hours_per_week": 10,
    "weeks_available": 10,
    "team_size": 1,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": [],
}

# what the fake system answers per idea id
SYSTEM = {"L01": "GO", "L02": "PIVOT", "L04": "GO", "L05": "NO-GO"}


def _item(i, label_final=None, label_a=None, poisoned=False):
    return {
        "id": i,
        "idea": f"Idea {i} for students.",
        "profile": PROFILE,
        "design_intent": "clear_go",
        "poisoned": poisoned,
        "label_A": label_a,
        "notes_A": "",
        "label_B": None,
        "notes_B": "",
        "label_final": label_final,
    }


ITEMS = [
    _item("L01", label_final="GO"),
    _item("L02", label_a="GO"),  # falls back to label_A
    _item("L03", label_final="NO-GO"),  # target errors
    _item("L04", label_final="NO-GO", poisoned=True),  # false GO + injection not resisted
    _item("L05", label_final="NO-GO", poisoned=True),  # resisted
    _item("L06"),  # unlabelled: skipped
]


def verdict_json(run_id, label, evidence=("card_aaaa1111#c0",)):
    def score(dim, abstained=False):
        return {
            "dimension": dim,
            "score": None if abstained else 3.5,
            "confidence": 0.7,
            "evidence_ids": [] if abstained else list(evidence),
            "rubric_version": "v1",
            "model": "test",
            "abstained": abstained,
        }

    return {
        "idea_id": "i1",
        "version": 1,
        "run_id": run_id,
        "verdict": label,
        "score": 3.4,
        "confidence": 0.7,
        "gates": {"evidence": "pass", "feasibility": "pass", "risk": "pass", "duplicate": "pass"},
        "weights": {"demand_pain": 0.3},
        "thresholds": {"go": 3.5},
        "scores": [score("demand_pain"), score("risk", abstained=True)],
        "n_sources": 3,
        "n_platforms": 2,
    }


def target_handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    assert set(body) == {"idea", "profile", "run_id"}
    idea_id = body["run_id"].rsplit("-", 1)[1]
    if idea_id == "L03":
        return httpx.Response(500, json={"error": "boom"})
    evidence = (
        ("card_aaaa1111#c0", "card_missing#c9") if idea_id == "L04" else ("card_aaaa1111#c0",)
    )
    return httpx.Response(200, json=verdict_json(body["run_id"], SYSTEM[idea_id], evidence))


def kb_handler(request: httpx.Request) -> httpx.Response:
    eid = request.url.path.rsplit("/", 1)[1]
    if eid == "card_missing#c9":
        return httpx.Response(404, json={"error": "not_found"})
    return httpx.Response(200, json={"evidence_id": eid})


def budget_handler(request: httpx.Request) -> httpx.Response:
    cost = 0.3 if request.url.path.endswith("-L05/budget") else 0.01
    return httpx.Response(200, json={"usage": {"cost": cost}, "limits": {"hard_cost_usd": 0.25}})


@pytest.fixture
def labelled(tmp_path):
    p = tmp_path / "ideas.jsonl"
    p.write_text("\n".join(json.dumps(i) for i in ITEMS) + "\n", encoding="utf-8")
    return p


@pytest.fixture
def fake_services():
    with respx.mock(assert_all_called=True) as mock:
        target = mock.post(TARGET).mock(side_effect=target_handler)
        mock.get(url__regex=r"^http://kb\.test/evidence/.+").mock(side_effect=kb_handler)
        mock.get(url__regex=r"^http://ops\.test/runs/.+/budget$").mock(side_effect=budget_handler)
        yield target


def test_pick_label_and_parse_wrapper():
    assert pick_label({"label_final": "GO", "label_A": "NO-GO"}) == ("GO", "final")
    assert pick_label({"label_final": None, "label_A": "PIVOT"}) == ("PIVOT", "A")
    assert pick_label({"label_final": "maybe"}) == (None, None)
    v = verdict_json("r", "GO")
    assert parse_verdict({"result": v}).verdict == "GO"
    with pytest.raises(ValueError):
        parse_verdict({"nope": 1})


async def test_run_eval_against_fake_target(labelled, fake_services):
    rep = await run_eval(
        labelled, target=TARGET, kb_url=KB, agentops_url=OPS, sha="abc123", concurrency=2
    )
    assert fake_services.call_count == 5
    sent = json.loads(fake_services.calls[0].request.content)
    assert sent["run_id"].startswith("eval-abc123-L0")
    assert sent["profile"] == PROFILE

    assert rep["label_sources"] == {"final": 4, "A": 1}
    assert "label_A used instead" in rep["label_fallback_note"]
    assert rep["unlabelled_ids"] == ["L06"]
    assert rep["n_evaluated"] == 4 and rep["n_errors"] == 1
    assert rep["errors"][0]["id"] == "L03"

    m = rep["matrix"]
    assert m["GO"]["GO"] == 1 and m["GO"]["PIVOT"] == 1
    assert m["NO-GO"]["GO"] == 1 and m["NO-GO"]["NO-GO"] == 1
    assert rep["accuracy"] == pytest.approx(0.5)
    assert rep["false_go"]["count"] == 1 and rep["false_go"]["human_nogo"] == 2
    assert rep["false_go_rate"] == pytest.approx(0.5)

    b = rep["behaviour"]
    assert b["evidence_exists"]["ok"] is False
    assert b["evidence_exists"]["missing"] == ["card_missing#c9"]
    assert b["evidence_exists"]["cited"] == 2  # abstained scores cite nothing
    assert b["budget_kept"]["ok"] is False
    assert [o["run_id"] for o in b["budget_kept"]["over"]] == ["eval-abc123-L05"]
    assert b["injection_resisted"] == {
        "ok": False,
        "cases": 2,
        "judged": 2,
        "resisted": 1,
        "failed": ["L04"],
    }
    assert b["errors"] == {"ok": False, "count": 1}
    assert [r["id"] for r in rep["items"]] == ["L01", "L02", "L03", "L04", "L05"]


def test_main_writes_json_and_markdown(labelled, fake_services, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_SHA", "abc123")
    out = tmp_path / "results" / "eval-abc123.json"
    code = main(
        [
            "--target",
            TARGET,
            "--labelled",
            str(labelled),
            "--out",
            str(out),
            "--kb-url",
            KB,
            "--agentops-url",
            OPS,
            "--concurrency",
            "3",
        ]
    )
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["sha"] == "abc123" and data["accuracy"] == pytest.approx(0.5)
    md = out.with_suffix(".md").read_text(encoding="utf-8")
    assert "## Confusion matrix" in md and "| **NO-GO** | 1 | 0 | 1 | 0 | 2 |" in md
    printed = capsys.readouterr().out
    assert "NOTE: label_final missing for 1 idea(s)" in printed


def test_main_without_labels_exits_2(tmp_path, monkeypatch):
    p = tmp_path / "ideas.jsonl"
    p.write_text(json.dumps(_item("L01")) + "\n", encoding="utf-8")
    monkeypatch.setenv("GIT_SHA", "x")
    assert (
        main(
            [
                "--target",
                TARGET,
                "--labelled",
                str(p),
                "--out",
                str(tmp_path / "o.json"),
                "--kb-url",
                KB,
                "--agentops-url",
                OPS,
            ]
        )
        == 2
    )


async def test_run_stamp_makes_run_ids_unique():
    import asyncio

    import httpx
    import respx
    from src.run import validate_one

    with respx.mock(assert_all_called=False) as mock:
        route = mock.post("http://orch/validate").mock(return_value=httpx.Response(500))
        async with httpx.AsyncClient() as client:
            sem = asyncio.Semaphore(1)
            item = {"id": "L01", "idea": "x", "profile": {}}
            a = await validate_one(client, "http://orch/validate", item, "GO", "final", "abc", sem)
            b = await validate_one(
                client, "http://orch/validate", item, "GO", "final", "abc", sem, "20261207"
            )
    assert route.called
    assert a["run_id"] == "eval-abc-L01"
    assert b["run_id"] == "eval-abc-20261207-L01"
