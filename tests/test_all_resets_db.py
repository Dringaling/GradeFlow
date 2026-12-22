"""Regression test ensuring 'handle_all' removes and recreates the class SQLite DB."""

from pathlib import Path
from unittest.mock import patch

from gradeflow.cli import handle_all


def test_handle_all_deletes_existing_db_before_import(tmp_path: Path) -> None:
    """Running handle_all removes data/{class_key}/grades.db before calling handle_import."""
    rules_path = tmp_path / "config" / "rules.toml"
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    rules_path.write_text(
        '[paths]\ninput_dir = "input"\ndb_path = "data/{class_key}/grades.db"\n',
        encoding="utf-8",
    )
    db_path = tmp_path / "data" / "XNTHK3" / "grades.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_bytes(b"stale-db")
    wal_path = Path(f"{db_path}-wal")
    shm_path = Path(f"{db_path}-shm")
    wal_path.write_bytes(b"wal")
    shm_path.write_bytes(b"shm")

    existed_during_import: list[bool] = []

    def fake_import(**_kwargs) -> int:
        existed_during_import.append(db_path.exists())
        return 0

    with (
        patch("gradeflow.cli.handle_import", side_effect=fake_import),
        patch("gradeflow.cli.handle_check", return_value=0),
        patch("gradeflow.cli.handle_export", return_value=tmp_path / "out.xlsx"),
    ):
        assert handle_all(class_key="XNTHK3", root_dir=tmp_path) == 0

    assert existed_during_import == [False]
    assert not wal_path.exists()
    assert not shm_path.exists()
