"""M11 Verdict Engine: pure, deterministic decision code (no LLM, no I/O)."""

from .config import EngineConfig
from .decide import decide, decide_whatif, sensitivity_report
from .errors import EngineInputError

__all__ = ["EngineConfig", "EngineInputError", "decide", "decide_whatif", "sensitivity_report"]
