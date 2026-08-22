from __future__ import annotations

from football_quant.release import reproducibility_manifest


def test_release_manifest_hashes_source_files(tmp_path):
    (tmp_path / "src" / "football_quant").mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (tmp_path / "src" / "football_quant" / "one.py").write_text("x = 1\n", encoding="utf-8")
    report = reproducibility_manifest(tmp_path)
    assert report["scope"] == "English Premier League only"
    assert "src/football_quant/one.py" in report["files"]
