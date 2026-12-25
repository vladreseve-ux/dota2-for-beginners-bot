from __future__ import annotations

from pathlib import Path

from scripts.validate_data import run_validation

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def test_curated_data_schema_and_integrity() -> None:
    report = run_validation(DATA_DIR, strict_coverage=False)
    assert report.errors == [], f"Data validation errors:\n" + "\n".join(report.errors)
