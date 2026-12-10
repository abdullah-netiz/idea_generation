"""LLM_SEED: sent with every request so repeated evaluation runs are comparable."""

from common.llm import llm_seed


def test_seed_default(monkeypatch) -> None:
    monkeypatch.delenv("LLM_SEED", raising=False)
    assert llm_seed() == 42


def test_seed_env_and_disable(monkeypatch) -> None:
    monkeypatch.setenv("LLM_SEED", "7")
    assert llm_seed() == 7
    monkeypatch.setenv("LLM_SEED", "")
    assert llm_seed() is None
