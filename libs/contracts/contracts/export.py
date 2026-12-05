"""Write JSON Schema files for every contract (used by the UI to generate TypeScript types).

Usage: python -m contracts.export [out_dir]   (default: libs/contracts/schemas)
"""

import json
import sys
from pathlib import Path

from pydantic import BaseModel

import contracts


def export(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name in contracts.__all__:
        obj = getattr(contracts, name)
        if isinstance(obj, type) and issubclass(obj, BaseModel):
            path = out_dir / f"{name}.json"
            path.write_text(json.dumps(obj.model_json_schema(), indent=2) + "\n", encoding="utf-8")
            written.append(path)
    return written


if __name__ == "__main__":
    default = Path(__file__).resolve().parent.parent / "schemas"
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else default
    for p in export(target):
        print(p)
