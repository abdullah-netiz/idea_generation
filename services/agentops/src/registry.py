"""Prompt & rubric registry: every file under prompts/ and rubrics/ with version and sha256.

Version of a file = YAML top-level `version` (for .yaml/.yml), else a `vN` / `vN.M` token in the
file name (e.g. `skeptic_v2.md`, `score.v1.txt`), else null. `rubrics/VERSION` holds the rubric
set version (e.g. "r1"); snapshots are saved as $TRACE_DIR/../registry/<rubric_set_version>.json.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from common.settings import find_dir

REGISTRY_KINDS = ("prompts", "rubrics")
VERSION_IN_NAME = re.compile(r"(?:^|[._@-])v(\d+(?:\.\d+)*)(?=$|[._-])", re.I)
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.\-]")


def parse_version(path: Path, content: bytes) -> str | None:
    if path.name == "VERSION":
        text = content.decode("utf-8", errors="replace").strip()
        return text or None
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            data = yaml.safe_load(content.decode("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError):
            data = None
        if isinstance(data, dict) and data.get("version") is not None:
            return str(data["version"])
    m = VERSION_IN_NAME.search(path.stem)
    if m:
        return "v" + m.group(1)
    return None


def scan_dir(kind: str, root: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not root.is_dir():
        return entries
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        content = p.read_bytes()
        entries.append(
            {
                "path": f"{kind}/{rel.as_posix()}",
                "kind": kind,
                "name": p.stem,
                "version": parse_version(p, content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content),
            }
        )
    return entries


def registry_roots() -> dict[str, Path]:
    roots = {}
    for kind in REGISTRY_KINDS:
        d = find_dir(kind)
        if d.is_dir():
            roots[kind] = d
    return roots


def rubric_set_version(roots: dict[str, Path]) -> str:
    rub = roots.get("rubrics")
    if rub is not None and (rub / "VERSION").is_file():
        v = (rub / "VERSION").read_text(encoding="utf-8").strip()
        if v:
            return v
    return "unknown"


def snapshot(roots: dict[str, Path] | None = None, git_sha: str = "unknown") -> dict[str, Any]:
    roots = registry_roots() if roots is None else roots
    files: list[dict[str, Any]] = []
    for kind in REGISTRY_KINDS:
        if kind in roots:
            files.extend(scan_dir(kind, roots[kind]))
    return {
        "git_sha": git_sha,
        "rubric_set_version": rubric_set_version(roots),
        "created_at": datetime.now(UTC).isoformat(),
        "n_files": len(files),
        "files": files,
    }


def diff_snapshots(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    fa = {f["path"]: f for f in a.get("files", [])}
    fb = {f["path"]: f for f in b.get("files", [])}
    changed = []
    unchanged = 0
    for path in sorted(set(fa) & set(fb)):
        if fa[path]["sha256"] == fb[path]["sha256"]:
            unchanged += 1
            continue
        changed.append(
            {
                "path": path,
                "from_version": fa[path].get("version"),
                "to_version": fb[path].get("version"),
                "from_sha256": fa[path]["sha256"],
                "to_sha256": fb[path]["sha256"],
            }
        )
    return {
        "from": {k: a.get(k) for k in ("rubric_set_version", "git_sha", "created_at")},
        "to": {k: b.get(k) for k in ("rubric_set_version", "git_sha", "created_at")},
        "added": [fb[p] for p in sorted(set(fb) - set(fa))],
        "removed": [fa[p] for p in sorted(set(fa) - set(fb))],
        "changed": changed,
        "unchanged": unchanged,
    }


def safe_name(name: str) -> str:
    return SAFE_NAME.sub("_", name) or "unknown"


def save_snapshot(snap: dict[str, Any], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{safe_name(snap['rubric_set_version'])}.json"
    path.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
    return path


def load_snapshot(name: str, directory: Path) -> dict[str, Any] | None:
    path = directory / f"{safe_name(name)}.json"
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def list_snapshots(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(p.stem for p in directory.glob("*.json"))
