"""Load versioned YAML config files (config/*.yaml, mounted as ConfigMaps in Kubernetes)."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .settings import find_dir


def config_dir() -> Path:
    return find_dir("config", marker="verdict.yaml")


@lru_cache
def load_config(name: str) -> dict[str, Any]:
    """load_config("budgets") reads config/budgets.yaml. Cached for the process lifetime."""
    path = config_dir() / f"{name}.yaml"
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping")
    return data


def reload_config() -> None:
    load_config.cache_clear()
