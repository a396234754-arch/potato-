from __future__ import annotations

from football_quant.provenance import materialize_audit_objects, source_record


def test_audit_objects_are_content_addressed_and_deduplicated(tmp_path):
    source = tmp_path / "source.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    payload = {"audit_manifest": {"sources": {"matches": source_record(source)}}}
    materialize_audit_objects(payload, tmp_path / "audit")
    record = payload["audit_manifest"]["sources"]["matches"]
    archived = tmp_path / "audit" / "objects" / record["sha256"]
    assert archived.read_bytes() == source.read_bytes()
    materialize_audit_objects(payload, tmp_path / "audit")
    assert len(list((tmp_path / "audit" / "objects").iterdir())) == 1
