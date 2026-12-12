"""Durable refresh state and a shared non-overlapping report runner."""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import subprocess
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

LOGGER = logging.getLogger(__name__)


class ReplayedEventError(RuntimeError):
    """Raised when a webhook event identifier has already been accepted."""


@dataclass(frozen=True, slots=True)
class RefreshSnapshot:
    requested_generation: int
    completed_generation: int

    @property
    def pending(self) -> bool:
        return self.requested_generation > self.completed_generation


class RefreshState:
    """Small SQLite queue that survives receiver and host restarts."""

    def __init__(self, path: Path, *, replay_retention_seconds: int = 86_400) -> None:
        self.path = path
        self.replay_retention_seconds = replay_retention_seconds
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
        except BaseException:
            connection.rollback()
            raise
        else:
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS refresh_state (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    requested_generation INTEGER NOT NULL,
                    completed_generation INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO refresh_state (
                    singleton, requested_generation, completed_generation
                ) VALUES (1, 0, 0);
                CREATE TABLE IF NOT EXISTS webhook_events (
                    event_id TEXT PRIMARY KEY,
                    received_at INTEGER NOT NULL
                );
                """
            )

    def request(self, event_id: str, *, received_at: int) -> int:
        """Persist a unique event and return its monotonically increasing generation."""

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM webhook_events WHERE received_at < ?",
                (received_at - self.replay_retention_seconds,),
            )
            try:
                connection.execute(
                    "INSERT INTO webhook_events (event_id, received_at) VALUES (?, ?)",
                    (event_id, received_at),
                )
            except sqlite3.IntegrityError as error:
                raise ReplayedEventError(event_id) from error
            connection.execute(
                """
                UPDATE refresh_state
                SET requested_generation = requested_generation + 1
                WHERE singleton = 1
                """
            )
            row = connection.execute(
                "SELECT requested_generation FROM refresh_state WHERE singleton = 1"
            ).fetchone()
        if row is None:
            raise RuntimeError("Refresh state is unavailable")
        return int(row[0])

    def snapshot(self) -> RefreshSnapshot:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT requested_generation, completed_generation
                FROM refresh_state
                WHERE singleton = 1
                """
            ).fetchone()
        if row is None:
            raise RuntimeError("Refresh state is unavailable")
        return RefreshSnapshot(int(row[0]), int(row[1]))

    def mark_completed(self, generation: int) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE refresh_state
                SET completed_generation = MAX(completed_generation, ?)
                WHERE singleton = 1
                """,
                (generation,),
            )


@contextmanager
def exclusive_file_lock(path: Path) -> Iterator[None]:
    """Take a cross-process lock shared by timer and webhook generations."""

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":  # pragma: no cover - production uses Rocky Linux.
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:  # pragma: no branch
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


CommandRunner = Callable[[Sequence[str]], int]


def _run_command(command: Sequence[str]) -> int:
    return subprocess.run(list(command), check=False).returncode


class RefreshCoordinator:
    """Run the fixed generator command and preserve follow-up requests."""

    def __init__(
        self,
        *,
        state: RefreshState,
        lock_path: Path,
        command: Sequence[str],
        published_file: Path | None = None,
        published_mode: int | None = None,
        runner: CommandRunner = _run_command,
    ) -> None:
        if not command:
            raise ValueError("A fixed report generator command is required")
        if (published_file is None) != (published_mode is None):
            raise ValueError("Published file and mode must be configured together")
        self.state = state
        self.lock_path = lock_path
        self.command = tuple(command)
        self.published_file = published_file
        self.published_mode = published_mode
        self.runner = runner

    def run_once(self, *, force: bool = False) -> int | None:
        """Return None when idle, otherwise the generator-compatible exit status."""

        with exclusive_file_lock(self.lock_path):
            snapshot = self.state.snapshot()
            if not force and not snapshot.pending:
                return None
            target_generation = snapshot.requested_generation
            result = self.runner(self.command)
            if result != 0:
                LOGGER.error("Running report generator exited with status %s", result)
                return result
            if self.published_file is not None and self.published_mode is not None:
                try:
                    self.published_file.chmod(self.published_mode)
                except OSError:
                    LOGGER.exception("Unable to set the published report mode")
                    return 1
            self.state.mark_completed(target_generation)
            return 0


def _mode(value: str) -> int:
    try:
        parsed = int(value, 8)
    except ValueError as error:
        raise argparse.ArgumentTypeError("mode must be an octal value") from error
    if not 0 <= parsed <= 0o7777:
        raise argparse.ArgumentTypeError("mode must be between 0000 and 7777")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the report generator under the shared refresh lock."
    )
    parser.add_argument("--state-db", type=Path, required=True)
    parser.add_argument("--lock-file", type=Path, required=True)
    parser.add_argument("--published-file", type=Path)
    parser.add_argument("--published-mode", type=_mode)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    coordinator = RefreshCoordinator(
        state=RefreshState(args.state_db),
        lock_path=args.lock_file,
        command=command,
        published_file=args.published_file,
        published_mode=args.published_mode,
    )
    result = coordinator.run_once(force=True)
    return 0 if result is None else result


if __name__ == "__main__":
    raise SystemExit(main())
