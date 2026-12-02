import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent

# kb's `src` package (InMemoryRetriever, Embedder, Reranker) and the shared libs.
for p in (HERE, REPO / "services" / "kb", REPO / "libs" / "contracts", REPO / "libs" / "common"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

os.environ.setdefault("TRACE_SINK", "stdout")
