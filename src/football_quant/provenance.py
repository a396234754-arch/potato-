"""Content-addressed provenance helpers for reproducible prediction audits."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any


def sha256_file(source: Path) -> str:
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_record(source: Path | None, *, as_of_utc: str | None = None) -> dict[str, Any]:
    if source is None:
        return {"path": None, "exists": False, "sha256": None, "bytes": 0, "as_of_utc": as_of_utc}
    path = source.resolve()
    if not path.is_file():
        return {"path": str(path), "exists": False, "sha256": None, "bytes": 0, "as_of_utc": as_of_utc}
    return {
        "path": str(path),
        "exists": True,
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "as_of_utc": as_of_utc,
    }


def materialize_audit_objects(payload: dict[str, Any], audit_root: Path) -> None:
    """Copy each immutable input once, keyed by its SHA-256 digest."""
    objects = audit_root / "objects"
    for record in (payload.get("audit_manifest") or {}).get("sources", {}).values():
        if not isinstance(record, dict) or not record.get("exists") or not record.get("sha256"):
            continue
        source = Path(str(record["path"]))
        if not source.is_file() or sha256_file(source) != record["sha256"]:
            raise ValueError(f"audit source changed before archival: {source}")
        destination = objects / str(record["sha256"])
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            temporary = destination.with_suffix(".tmp")
            shutil.copyfile(source, temporary)
            temporary.replace(destination)
        record["audit_object"] = str(destination.resolve())


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
