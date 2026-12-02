"""Runtime settings, read from environment variables (Kubernetes ConfigMap / .env)."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def find_dir(name: str, marker: str | None = None) -> Path:
    """Find a top-level folder (config/, rubrics/, prompts/) by walking up from the cwd.

    In containers the folders are copied to /app/<name>; in tests the cwd is a service folder.
    """
    env = os.environ.get(f"{name.upper()}_DIR")
    if env:
        return Path(env)
    here = Path.cwd().resolve()
    for d in (here, *here.parents):
        candidate = d / name
        if candidate.is_dir() and (marker is None or (candidate / marker).exists()):
            return candidate
    return here / name


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "service"
    log_level: str = "INFO"

    redis_url: str = "redis://redis:6379/0"

    profile_url: str = "http://profile:8000"
    orchestrator_url: str = "http://orchestrator:8000"
    tools_url: str = "http://tools:8000"
    kb_url: str = "http://kb:8000"
    analyst_url: str = "http://analyst:8000"
    scouts_url: str = "http://scouts:8000"
    ideation_url: str = "http://ideation:8000"
    validators_url: str = "http://validators:8000"
    scorer_url: str = "http://scorer:8000"
    verdict_url: str = "http://verdict:8000"
    critic_url: str = "http://critic:8000"
    agentops_url: str = "http://agentops:8000"

    # hosted LLM (OpenAI-compatible). The API key is only given to M5 (tools).
    hosted_llm_base_url: str = "https://api.groq.com/openai/v1"
    hosted_llm_model: str = "llama-3.1-8b-instant"

    trace_sink: str = "http"  # "http" | "stdout"
    replay_run: str | None = None
    replay_file: str | None = None

    http_timeout_s: float = 15.0
    http_retries: int = 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
