"""Validate and store document files under server-generated names."""

import logging
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from shutil import disk_usage
from typing import BinaryIO
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from app.core.config import settings

logger = logging.getLogger(__name__)
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}


class DocumentError(ValueError):
    def __init__(
        self, message: str, status_code: int = 400, *, code: str | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class StoredFile:
    filename: str
    storage_key: str
    content_type: str
    file_size: int


def storage_path(storage_key: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:pdf|docx|md|markdown)", storage_key):
        raise DocumentError("Invalid document storage key.")
    root = settings.DOCUMENT_STORAGE_DIR.resolve()
    path = root / storage_key
    if path.is_symlink() or path.resolve().parent != root:
        raise DocumentError("Invalid document storage path.")
    return path


def discard_file(storage_key: str) -> None:
    try:
        storage_path(storage_key).unlink(missing_ok=True)
    except (OSError, DocumentError):
        logger.warning("Could not remove stored file %s", storage_key)


def validate_docx(path: Path) -> None:
    """Check the package without extracting any member to disk."""
    try:
        with ZipFile(path) as archive:
            members = archive.infolist()
            if (
                len(members) > 2_000
                or sum(m.file_size for m in members) > 40 * 1024 * 1024
            ):
                raise DocumentError("DOCX exceeds the expanded package limit.")
            names = {member.filename for member in members}
            if any(
                PurePosixPath(name).is_absolute()
                or ".." in PurePosixPath(name).parts
                or "\\" in name
                for name in names
            ):
                raise DocumentError("DOCX contains invalid package paths.")
            if not {"[Content_Types].xml", "word/document.xml"} <= names:
                raise DocumentError("The file is not a Word DOCX document.")
            if len(names) != len(members) or any(m.flag_bits & 1 for m in members):
                raise DocumentError("DOCX contains duplicate or encrypted entries.")
    except BadZipFile as exc:
        raise DocumentError("Corrupt DOCX package.") from exc


def _check_content(path: Path, extension: str) -> None:
    if extension == ".pdf":
        with path.open("rb") as handle:
            if handle.read(5) != b"%PDF-":
                raise DocumentError("Invalid PDF signature.", 415)
    elif extension == ".docx":
        validate_docx(path)
    else:
        try:
            with path.open(encoding="utf-8-sig") as handle:
                while chunk := handle.read(65_536):
                    if "\x00" in chunk:
                        raise DocumentError("Markdown must be a UTF-8 text file.", 415)
        except UnicodeDecodeError as exc:
            raise DocumentError("Markdown must be a UTF-8 text file.", 415) from exc


def save_upload(upload: BinaryIO, original_name: str | None) -> StoredFile:
    basename = (original_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    basename = "".join(
        character for character in basename if character.isprintable()
    ).strip()
    if not basename or len(basename) > 255:
        raise DocumentError("Provide a filename of 1 to 255 characters.")

    extension = Path(basename).suffix.lower()
    content_type = CONTENT_TYPES.get(extension)
    if content_type is None:
        raise DocumentError("Supported formats: PDF, DOCX and Markdown.", 415)

    key = uuid4().hex + extension
    target = storage_path(key)
    created = False
    size = 0
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if settings.RELEASE_GUARDS_ENABLED and (
            disk_usage(target.parent).free
            < settings.UPLOAD_MIN_FREE_BYTES + settings.MAX_UPLOAD_BYTES
        ):
            raise DocumentError("Storage is temporarily unavailable.", 507)
        with target.open("xb") as handle:
            created = True
            while chunk := upload.read(65_536):
                size += len(chunk)
                if size > settings.MAX_UPLOAD_BYTES:
                    raise DocumentError("Document exceeds the upload size limit.", 413)
                handle.write(chunk)
        if size == 0:
            raise DocumentError("The uploaded file is empty.")
        _check_content(target, extension)
    except (DocumentError, OSError):
        if created:
            discard_file(key)
        raise
    return StoredFile(basename, key, content_type, size)
