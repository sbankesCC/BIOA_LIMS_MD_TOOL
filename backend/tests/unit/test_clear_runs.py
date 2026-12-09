"""Tests for the dev cleanup command: dry run changes nothing, delete leaves nothing behind."""

import sqlite3
from pathlib import Path

import pytest

from app.admin.clear_runs import build_parser, make_plan, run_command
from app.settings import Settings
from app.storage.review_db import ReviewDatabase


def make_settings(tmp_path: Path) -> Settings:
    """Return settings that point every store into the temp folder."""
    (tmp_path / "data").mkdir(exist_ok=True)
    values = {
        "STORAGE_DIR": str(tmp_path / "data"),
        "REVIEW_DB": str(tmp_path / "data" / "review.sqlite"),
        "CHECKPOINT_DB": str(tmp_path / "data" / "checkpoints.sqlite"),
    }
    return Settings(_env_file=None, **values)  # pyright: ignore[reportCallIssue]


def add_run(settings: Settings, run_id: str, is_in_review_db: bool = True) -> None:
    """Create one run's rows, checkpoint rows and folder with an upload."""
    review_path = settings.require_path("REVIEW_DB")
    if is_in_review_db:
        database = ReviewDatabase(review_path)
        with database.transaction() as connection:
            connection.execute(
                "INSERT INTO runs (run_id, name, created_by, created_at, config_versions, status)"
                " VALUES (?, 'demo', 'tester', '2026-01-01', '{}', 'in_review')",
                (run_id,),
            )
            connection.execute(
                "INSERT INTO records (run_id, record_id, position, data) VALUES (?, 'r1', 0, '{}')",
                (run_id,),
            )
            connection.execute(
                "INSERT INTO audit_events (run_id, data) VALUES (?, '{}')", (run_id,)
            )
        database.close()
    with sqlite3.connect(settings.require_path("CHECKPOINT_DB")) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS checkpoints (thread_id TEXT)")
        connection.execute("CREATE TABLE IF NOT EXISTS writes (thread_id TEXT)")
        connection.execute("INSERT INTO checkpoints VALUES (?)", (run_id,))
        connection.execute("INSERT INTO writes VALUES (?)", (run_id,))
    upload = settings.require_path("STORAGE_DIR") / "runs" / run_id / "uploads" / "doc01"
    upload.mkdir(parents=True)
    (upload / "method.txt").write_text("synthetic")


def count_rows(path: Path, table: str) -> int:
    """Return how many rows a table holds."""
    with sqlite3.connect(path) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608


def test_dry_run_deletes_nothing(tmp_path: Path) -> None:
    """A dry run leaves every file and row in place."""
    settings = make_settings(tmp_path)
    add_run(settings, "run_0001")
    arguments = build_parser().parse_args(["--all"])
    assert run_command(arguments, settings) == 0
    assert (tmp_path / "data" / "runs" / "run_0001" / "uploads" / "doc01" / "method.txt").exists()
    assert count_rows(settings.require_path("REVIEW_DB"), "runs") == 1


def test_delete_removes_review_rows_audit_checkpoints_and_folder(tmp_path: Path) -> None:
    """Deleting one run removes all its stored data and keeps other runs."""
    settings = make_settings(tmp_path)
    add_run(settings, "run_0001")
    add_run(settings, "run_0002")
    arguments = build_parser().parse_args(["--run", "run_0001", "--yes"])
    assert run_command(arguments, settings) == 0
    review_path = settings.require_path("REVIEW_DB")
    checkpoint_path = settings.require_path("CHECKPOINT_DB")
    # Only run_0001 is gone; run_0002 is untouched
    assert not (tmp_path / "data" / "runs" / "run_0001").exists()
    assert (tmp_path / "data" / "runs" / "run_0002").exists()
    for table in ("runs", "records", "audit_events"):
        assert count_rows(review_path, table) == 1
    for table in ("checkpoints", "writes"):
        assert count_rows(checkpoint_path, table) == 1


def test_all_clears_leftover_folders_that_have_no_database_rows(tmp_path: Path) -> None:
    """--all also clears folders and checkpoints with no review database row."""
    settings = make_settings(tmp_path)
    add_run(settings, "run_0001", is_in_review_db=False)
    arguments = build_parser().parse_args(["--all", "--yes"])
    assert run_command(arguments, settings) == 0
    assert not (tmp_path / "data" / "runs" / "run_0001").exists()
    assert count_rows(settings.require_path("CHECKPOINT_DB"), "checkpoints") == 0


def test_run_id_that_leaves_the_runs_folder_is_refused(tmp_path: Path) -> None:
    """A run ID that points outside the runs folder is refused."""
    settings = make_settings(tmp_path)
    with pytest.raises(ValueError, match="plain run ID"):
        make_plan(settings, "../outside")


def test_missing_choice_is_refused(tmp_path: Path) -> None:
    """Giving neither --run nor --all is refused."""
    settings = make_settings(tmp_path)
    assert run_command(build_parser().parse_args([]), settings) == 1
