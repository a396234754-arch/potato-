"""Create a reproducibility manifest for a stable release candidate."""

from __future__ import annotations

import importlib.metadata
import json
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .provenance import sha256_file
from . import __version__


CORE_DISTRIBUTIONS = ("pandas", "penaltyblog", "requests", "scipy", "soccerdata", "pytest")


def _git_head(root: Path) -> str | None:
    head = root / ".git/HEAD"
    if not head.is_file():
        return None
    value = head.read_text(encoding="utf-8").strip()
    if value.startswith("ref: "):
        reference = root / ".git" / value[5:]
        return reference.read_text(encoding="utf-8").strip() if reference.is_file() else value
    return value


def reproducibility_manifest(root: Path = Path(".")) -> dict[str, Any]:
    tracked_inputs = [root / "pyproject.toml", root / "requirements.lock", root / ".gitattributes", *sorted((root / "src/football_quant").glob("*.py")), *sorted((root / "scripts").glob("*.ps1"))]
    files = {
        path.relative_to(root).as_posix(): {"sha256": sha256_file(path), "bytes": path.stat().st_size}
        for path in tracked_inputs
        if path.is_file()
    }
    dependencies = {}
    for name in CORE_DISTRIBUTIONS:
        try:
            dependencies[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            dependencies[name] = None
    dependencies["football-quant"] = __version__
    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "English Premier League only",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "git_head": _git_head(root),
        "dependencies": dependencies,
        "files": files,
        "runtime_artifacts": {
            "market_calibration": str((root / "models/market_calibration.json").resolve()),
            "predictions": str((root / "reports/predictions").resolve()),
            "audit_objects": str((root / "reports/audit/objects").resolve()),
        },
    }


def save_manifest(payload: dict[str, Any], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)
