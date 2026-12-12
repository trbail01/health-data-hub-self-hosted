from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath, PureWindowsPath
from uuid import uuid4
from zipfile import BadZipFile, ZipFile, ZipInfo

from health_data_hub.database.base import HealthDataStore
from health_data_hub.models.apple_health import CompletedImport, ImportDetails
from health_data_hub.services.apple_health_importer import AppleHealthImporter

LOGGER = logging.getLogger(__name__)
_COPY_BUFFER_SIZE = 1024 * 1024


class ArchiveValidationError(ValueError):
    """Raised when an archive is unsafe, corrupt, or not an Apple Health export."""


class DuplicateArchiveError(RuntimeError):
    """Raised when the same archive has already completed successfully."""

    def __init__(self, previous: CompletedImport) -> None:
        self.previous = previous
        super().__init__(
            f"Archive SHA-256 {previous.file_sha256} was already imported "
            f"as import {previous.import_id}."
        )


@dataclass(slots=True, frozen=True)
class ArchiveMember:
    archive_name: str
    relative_path: Path
    is_directory: bool


@dataclass(slots=True, frozen=True)
class ValidatedArchive:
    export_member: ArchiveMember
    extracted_members: tuple[ArchiveMember, ...]
    routes_present: bool


@dataclass(slots=True, frozen=True)
class IngestionResult:
    import_id: int | str
    file_sha256: str
    archive_path: Path
    counts: dict[str, int]


def calculate_sha256(path: Path) -> str:
    """Calculate a file SHA-256 without loading the archive into memory."""

    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_COPY_BUFFER_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _normalized_member_path(info: ZipInfo) -> PurePosixPath:
    name = info.filename
    if not name or "\x00" in name:
        raise ArchiveValidationError("ZIP contains an empty or invalid member name.")
    if name.startswith(("/", "\\")) or PureWindowsPath(name).drive:
        raise ArchiveValidationError(f"ZIP member uses an absolute path: {name!r}")

    normalized_name = name.replace("\\", "/")
    path = PurePosixPath(normalized_name)
    if any(part == ".." for part in path.parts):
        raise ArchiveValidationError(f"ZIP member attempts path traversal: {name!r}")
    if not path.parts or path == PurePosixPath("."):
        raise ArchiveValidationError(f"ZIP member has an invalid path: {name!r}")

    unix_mode = info.external_attr >> 16
    file_type = stat.S_IFMT(unix_mode)
    allowed_types = {0, stat.S_IFREG, stat.S_IFDIR}
    if file_type not in allowed_types or stat.S_ISLNK(unix_mode):
        raise ArchiveValidationError(f"ZIP member is not a regular file: {name!r}")
    return path


def validate_archive(path: Path) -> ValidatedArchive:
    """Verify ZIP structure, integrity, and safe extraction paths."""

    try:
        with ZipFile(path) as archive:
            members: list[ArchiveMember] = []
            normalized_names: set[str] = set()
            for info in archive.infolist():
                if info.flag_bits & 0x1:
                    raise ArchiveValidationError(
                        f"Encrypted ZIP members are not supported: {info.filename!r}"
                    )
                normalized = _normalized_member_path(info)
                normalized_text = normalized.as_posix().rstrip("/")
                if normalized_text in normalized_names:
                    raise ArchiveValidationError(
                        f"ZIP contains duplicate extraction paths: {normalized_text!r}"
                    )
                normalized_names.add(normalized_text)
                members.append(
                    ArchiveMember(
                        archive_name=info.filename,
                        relative_path=Path(*normalized.parts),
                        is_directory=info.is_dir(),
                    )
                )

            expected_export_paths = {
                Path("export.xml"),
                Path("apple_health_export") / "export.xml",
            }
            export_members = [
                member
                for member in members
                if not member.is_directory
                and member.relative_path in expected_export_paths
            ]
            if len(export_members) != 1:
                raise ArchiveValidationError(
                    "ZIP must contain exactly one export.xml at the root or under "
                    "apple_health_export/."
                )

            export_member = export_members[0]
            route_directory = export_member.relative_path.parent / "workout-routes"
            route_members = tuple(
                member
                for member in members
                if member.relative_path != route_directory
                and route_directory in member.relative_path.parents
            )
            selected = (export_member, *route_members)

            corrupt_member = archive.testzip()
            if corrupt_member is not None:
                raise ArchiveValidationError(
                    f"ZIP integrity check failed for member: {corrupt_member!r}"
                )
    except ArchiveValidationError:
        raise
    except (BadZipFile, OSError, RuntimeError) as error:
        raise ArchiveValidationError(f"Invalid ZIP archive: {error}") from error

    return ValidatedArchive(
        export_member=export_member,
        extracted_members=selected,
        routes_present=any(not member.is_directory for member in route_members),
    )


def extract_validated_archive(
    archive_path: Path,
    destination: Path,
    validated: ValidatedArchive,
) -> Path:
    """Extract only export.xml and workout routes into a private directory."""

    _create_private_directory(destination)
    destination_root = destination.resolve()
    with ZipFile(archive_path) as archive:
        info_by_name = {info.filename: info for info in archive.infolist()}
        for member in validated.extracted_members:
            target = destination / member.relative_path
            resolved_target = target.resolve()
            if not resolved_target.is_relative_to(destination_root):
                raise ArchiveValidationError(
                    f"ZIP member escapes the processing directory: {member.archive_name!r}"
                )
            if member.is_directory:
                _create_private_directory(target)
                continue
            _create_private_directory(target.parent)
            with (
                archive.open(info_by_name[member.archive_name]) as source,
                target.open("xb") as output,
            ):
                shutil.copyfileobj(source, output, length=_COPY_BUFFER_SIZE)

    export_path = destination / validated.export_member.relative_path
    if not export_path.is_file():
        raise ArchiveValidationError("export.xml was not extracted successfully.")
    return export_path


def _create_private_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        LOGGER.debug("Unable to set private permissions on %s", path)


def _safe_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name).strip("._")
    return cleaned or "export.zip"


def _package_version() -> str:
    try:
        return f"health-data-hub/{version('health-data-hub')}"
    except PackageNotFoundError:
        return "health-data-hub/unknown"


def _copy_and_verify_archive(source: Path, destination: Path, expected_hash: str) -> None:
    _create_private_directory(destination.parent)
    partial = destination.with_name(f".{destination.name}.{uuid4().hex}.partial")
    try:
        shutil.copy2(source, partial)
        if calculate_sha256(partial) != expected_hash:
            raise OSError("Archived ZIP failed SHA-256 verification.")
        os.replace(partial, destination)
    finally:
        if partial.exists():
            partial.unlink()


def _concise_error(error: Exception) -> str:
    message = " ".join(str(error).split())
    return f"{type(error).__name__}: {message}"[:2_000]


class AppleHealthIngestionService:
    """Orchestrate ZIP validation, import execution, and file lifecycle."""

    def __init__(
        self,
        store: HealthDataStore,
        import_root: Path,
        *,
        batch_size: int = 5_000,
        commit_interval: int = 50_000,
        parse_routes: bool = True,
        parser_version: str | None = None,
    ) -> None:
        self.store = store
        self.import_root = import_root.expanduser().resolve()
        self.batch_size = batch_size
        self.commit_interval = commit_interval
        self.parse_routes = parse_routes
        self.parser_version = parser_version or _package_version()

    def ingest(self, archive_path: Path) -> IngestionResult:
        archive_path = archive_path.expanduser().resolve()
        if not archive_path.is_file():
            raise FileNotFoundError(f"Archive not found: {archive_path}")
        if self.batch_size <= 0 or self.commit_interval <= 0:
            raise ValueError("Batch size and commit interval must be greater than zero.")

        started_at = datetime.now().astimezone()
        file_sha256 = calculate_sha256(archive_path)
        file_size = archive_path.stat().st_size
        safe_filename = _safe_filename(archive_path.name)
        import_id: int | str | None = None
        processing_directory: Path | None = None
        processing_archive: Path | None = None
        extracted_directory: Path | None = None
        archive_destination: Path | None = None
        archive_copy_created = False

        for directory in ("incoming", "processing", "archive", "failed", "logs"):
            _create_private_directory(self.import_root / directory)

        self.store.initialize()
        try:
            previous = self.store.find_completed_import(file_sha256)
            if previous is not None:
                LOGGER.warning(
                    "Refused duplicate ZIP SHA-256 %s; successful import is %s",
                    file_sha256,
                    previous.import_id,
                )
                raise DuplicateArchiveError(previous)

            import_id = self.store.begin_import(
                ImportDetails(
                    source_path=str(archive_path),
                    source_size=file_size,
                    imported_at=started_at.isoformat(timespec="seconds"),
                    filename=archive_path.name,
                    file_sha256=file_sha256,
                    parser_version=self.parser_version,
                )
            )
            self.store.commit()
            LOGGER.info("Started import %s for ZIP SHA-256 %s", import_id, file_sha256)

            validated = validate_archive(archive_path)
            LOGGER.info(
                "Validated import %s archive; workout routes present: %s",
                import_id,
                validated.routes_present,
            )

            processing_directory = self.import_root / "processing" / str(import_id)
            _create_private_directory(processing_directory)
            processing_archive = processing_directory / safe_filename
            shutil.move(str(archive_path), processing_archive)
            if calculate_sha256(processing_archive) != file_sha256:
                raise OSError("Processing ZIP SHA-256 changed after staging.")

            extracted_directory = processing_directory / "extracted"
            export_path = extract_validated_archive(
                processing_archive,
                extracted_directory,
                validated,
            )

            importer = AppleHealthImporter(
                self.store,
                batch_size=self.batch_size,
                commit_interval=self.commit_interval,
                parse_routes=self.parse_routes,
            )
            outcome = importer.process_started_import(export_path, import_id)

            archive_directory = (
                self.import_root
                / "archive"
                / f"{started_at.year:04d}"
                / f"{started_at.month:02d}"
            )
            archive_destination = archive_directory / f"{import_id}-{safe_filename}"
            _copy_and_verify_archive(
                processing_archive,
                archive_destination,
                file_sha256,
            )
            archive_copy_created = True

            completed_at = datetime.now().astimezone().isoformat(timespec="seconds")
            self.store.complete_import(
                import_id,
                outcome.export_date,
                outcome.counts,
                completed_at=completed_at,
                stored_path=str(archive_destination),
            )
            self.store.commit()
            LOGGER.info("Completed import %s", import_id)

            self._cleanup_success(processing_directory)
            return IngestionResult(
                import_id=import_id,
                file_sha256=file_sha256,
                archive_path=archive_destination,
                counts=outcome.counts,
            )
        except DuplicateArchiveError:
            raise
        except Exception as error:
            self.store.rollback()
            if extracted_directory is not None and extracted_directory.exists():
                shutil.rmtree(extracted_directory, ignore_errors=True)
            if archive_copy_created and archive_destination is not None:
                try:
                    archive_destination.unlink(missing_ok=True)
                except OSError:
                    LOGGER.exception("Unable to remove incomplete archive lifecycle copy")

            failed_path: Path | None = None
            source_to_preserve = (
                processing_archive
                if processing_archive is not None and processing_archive.exists()
                else archive_path if archive_path.exists() else None
            )
            if source_to_preserve is not None and import_id is not None:
                failed_path = self.import_root / "failed" / f"{import_id}-{safe_filename}"
                try:
                    shutil.move(str(source_to_preserve), failed_path)
                except OSError:
                    LOGGER.exception("Unable to move failed import ZIP")
                    failed_path = source_to_preserve

            if import_id is not None:
                self.store.fail_import(
                    import_id,
                    _concise_error(error),
                    completed_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                    stored_path=str(failed_path) if failed_path is not None else None,
                )
            if processing_directory is not None and processing_directory.exists():
                try:
                    processing_directory.rmdir()
                except OSError:
                    LOGGER.warning(
                        "Processing directory requires manual review: %s",
                        processing_directory,
                    )
            raise
        finally:
            self.store.close()

    @staticmethod
    def _cleanup_success(processing_directory: Path) -> None:
        try:
            shutil.rmtree(processing_directory)
        except OSError:
            LOGGER.warning(
                "Import succeeded but processing cleanup requires manual review: %s",
                processing_directory,
            )


__all__ = [
    "AppleHealthIngestionService",
    "ArchiveValidationError",
    "DuplicateArchiveError",
    "IngestionResult",
    "ValidatedArchive",
    "calculate_sha256",
    "extract_validated_archive",
    "validate_archive",
]
