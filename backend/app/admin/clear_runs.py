"""Dev/demo cleanup command: delete runs and everything stored for them (not for production use).

`uv run python -m app.admin.clear_runs --all` is a dry run that lists what would go;
add `--yes` to delete. Removes review database rows, audit events, checkpoints and the run folder.
"""

import argparse
import shutil
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.settings import MissingSettingError, Settings, load_settings
from app.storage.review_db import ReviewDatabase
from app.storage.run_store import RUN_ID_PATTERN, RUNS_FOLDER

# Tables with a run_id column, children first so foreign keys allow the delete
REVIEW_TABLES = (
    "issue_history",
    "changes",
    "exports",
    "issues",
    "records",
    "audit_events",
    "runs",
)
# LangGraph checkpoint tables keyed by thread_id (one thread per run)
CHECKPOINT_TABLES = ("checkpoints", "writes")


@dataclass
class RunPlan:
    """What would be removed for one run ID."""

    run_id: str
    review_rows: dict[str, int] = field(default_factory=lambda: dict[str, int]())
    checkpoint_rows: int = 0
    file_count: int = 0
    size_bytes: int = 0
    has_folder: bool = False


def find_run_ids(
    review_path: Path, checkpoint_path: Path, storage_dir: Path, run_ids: list[str] | None
) -> list[str]:
    """Return the named run IDs, or (when none are named) every run found in any store."""
    if run_ids:
        for run_id in run_ids:
            if not RUN_ID_PATTERN.match(run_id):
                raise ValueError(f"'{run_id}' is not a run ID. Use a name like run_0001.")
        return sorted(set(run_ids))
    found: set[str] = set()
    if review_path.is_file():
        with sqlite3.connect(f"file:{review_path}?mode=ro", uri=True) as connection:
            found.update(row[0] for row in connection.execute("SELECT run_id FROM runs"))
    if checkpoint_path.is_file():
        with sqlite3.connect(f"file:{checkpoint_path}?mode=ro", uri=True) as connection:
            found.update(row[0] for row in connection.execute("SELECT thread_id FROM checkpoints"))
    runs_dir = storage_dir / RUNS_FOLDER
    if runs_dir.is_dir():
        found.update(path.name for path in runs_dir.iterdir() if path.is_dir())
    return sorted(found)


def count_review_rows(review_path: Path, run_id: str) -> dict[str, int]:
    """Count the review database rows of one run, per table (tables with none are left out)."""
    counts: dict[str, int] = {}
    if not review_path.is_file():
        return counts
    with sqlite3.connect(f"file:{review_path}?mode=ro", uri=True) as connection:
        for table in REVIEW_TABLES:
            query = f"SELECT COUNT(*) FROM {table} WHERE run_id = ?"  # noqa: S608 (fixed table names)
            count = connection.execute(query, (run_id,)).fetchone()[0]
            if count:
                counts[table] = count
    return counts


def count_checkpoint_rows(checkpoint_path: Path, run_id: str) -> int:
    """Count the checkpoint rows of one run."""
    if not checkpoint_path.is_file():
        return 0
    total = 0
    with sqlite3.connect(f"file:{checkpoint_path}?mode=ro", uri=True) as connection:
        for table in CHECKPOINT_TABLES:
            query = f"SELECT COUNT(*) FROM {table} WHERE thread_id = ?"  # noqa: S608
            total += connection.execute(query, (run_id,)).fetchone()[0]
    return total


def run_folder_path(storage_dir: Path, run_id: str) -> Path:
    """Return the run's folder; refuse any path that is not directly inside STORAGE_DIR/runs."""
    runs_dir = (storage_dir / RUNS_FOLDER).resolve()
    folder = (runs_dir / run_id).resolve()
    if folder.parent != runs_dir:
        raise ValueError(f"Run ID '{run_id}' points outside the runs folder. Use a plain run ID.")
    return folder


def make_plan(settings: Settings, run_id: str) -> RunPlan:
    """List everything stored for one run without changing anything."""
    storage_dir = settings.require_path("STORAGE_DIR")
    plan = RunPlan(run_id=run_id)
    plan.review_rows = count_review_rows(settings.require_path("REVIEW_DB"), run_id)
    plan.checkpoint_rows = count_checkpoint_rows(settings.require_path("CHECKPOINT_DB"), run_id)
    folder = run_folder_path(storage_dir, run_id)
    if folder.is_dir():
        files = [path for path in folder.rglob("*") if path.is_file()]
        plan.has_folder = True
        plan.file_count = len(files)
        plan.size_bytes = sum(path.stat().st_size for path in files)
    return plan


def delete_review_rows(review_path: Path, run_id: str) -> None:
    """Delete the run's review rows and audit events in one transaction."""
    if not review_path.is_file():
        return
    database = ReviewDatabase(review_path)
    try:
        with database.transaction() as connection:
            for table in REVIEW_TABLES:
                connection.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))  # noqa: S608
    finally:
        database.close()


def delete_checkpoint_rows(checkpoint_path: Path, run_id: str) -> None:
    """Delete the run's LangGraph checkpoints."""
    if not checkpoint_path.is_file():
        return
    with sqlite3.connect(checkpoint_path) as connection:
        for table in CHECKPOINT_TABLES:
            connection.execute(f"DELETE FROM {table} WHERE thread_id = ?", (run_id,))  # noqa: S608


def delete_run(settings: Settings, run_id: str) -> None:
    """Delete one run everywhere: review rows, checkpoints, then its folder."""
    delete_review_rows(settings.require_path("REVIEW_DB"), run_id)
    delete_checkpoint_rows(settings.require_path("CHECKPOINT_DB"), run_id)
    folder = run_folder_path(settings.require_path("STORAGE_DIR"), run_id)
    if folder.is_dir():
        shutil.rmtree(folder)


def format_plan(plans: list[RunPlan]) -> list[str]:
    """Return the report lines: one block per run, then the totals."""
    lines: list[str] = []
    for plan in plans:
        rows = ", ".join(f"{table} {count}" for table, count in plan.review_rows.items())
        lines.append(f"{plan.run_id}")
        lines.append(f"  review database: {rows or 'no rows'}")
        lines.append(f"  checkpoints: {plan.checkpoint_rows} rows")
        folder = f"{plan.file_count} files, {plan.size_bytes / 1_048_576:.1f} MB"
        lines.append(f"  run folder: {folder if plan.has_folder else 'none'}")
    total_mb = sum(plan.size_bytes for plan in plans) / 1_048_576
    lines.append(f"Total: {len(plans)} runs, {total_mb:.1f} MB of run folders")
    return lines


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser."""
    parser = argparse.ArgumentParser(prog="python -m app.admin.clear_runs", description=__doc__)
    parser.add_argument("--run", action="append", help="Run ID to clear (repeat for several).")
    parser.add_argument("--all", action="store_true", help="Clear every run found in any store.")
    parser.add_argument("--yes", action="store_true", help="Delete. Without it, nothing changes.")
    return parser


def run_command(arguments: argparse.Namespace, settings: Settings) -> int:
    """Print the plan; delete only when --yes was given."""
    if bool(arguments.run) == bool(arguments.all):
        print("Give either --run <id> (one or more) or --all.", file=sys.stderr)
        return 1
    run_ids = find_run_ids(
        settings.require_path("REVIEW_DB"),
        settings.require_path("CHECKPOINT_DB"),
        settings.require_path("STORAGE_DIR"),
        arguments.run,
    )
    plans = [make_plan(settings, run_id) for run_id in run_ids]
    print("\n".join(format_plan(plans)))
    if not arguments.yes:
        print("Dry run: nothing was deleted. Add --yes to delete.")
        return 0
    for plan in plans:
        delete_run(settings, plan.run_id)
    print(f"Deleted {len(plans)} runs.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; return 0 on success, 1 when something must be fixed first."""
    arguments = build_parser().parse_args(argv)
    try:
        return run_command(arguments, load_settings())
    except (MissingSettingError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
