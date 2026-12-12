"""Check the reviewed package boundary and obvious accidental disclosures."""

import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    paths = json.loads((ROOT / "distribution-files.json").read_text())
    denied = {
        ".git",
        ".env",
        "config",
        "private",
        "presentation",
        "time-logs",
        "__pycache__",
    }
    for name in paths:
        path = ROOT / name
        assert not denied.intersection(Path(name).parts), name
        assert path.suffix not in {".ipynb", ".db", ".sqlite3", ".pem", ".key"}, name
        assert path.is_file() and not path.is_symlink(), name
        if path.suffix != ".zip":
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"\b192\.168\.\d+\.\d+\b", text), name
            assert not re.search(
                r"\b(?:ghp_|github_pat_|sk-proj-)[A-Za-z0-9_]{15,}", text
            ), name
            assert "-----BEGIN PRIVATE KEY-----" not in text, name
    fixture = ROOT / "examples/synthetic-apple-health-export.zip"
    assert (
        hashlib.sha256(fixture.read_bytes()).hexdigest()
        == "20778846112eb3520c5c61d0c78462b6f5fe46e769be4655fecf604523f621ab"
    )
    with ZipFile(fixture) as archive:
        assert archive.testzip() is None
        assert b"SYNTHETIC DEPLOYMENT TEST" in archive.read(
            "apple_health_export/export.xml"
        )
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")
    print(
        f"PASS: {len(paths)} allowlisted files, MIT notice, synthetic fixture and disclosure checks."
    )


if __name__ == "__main__":
    main()
