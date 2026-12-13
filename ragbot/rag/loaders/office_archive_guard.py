"""Bound the metadata inspection of untrusted Office ZIP containers."""
from __future__ import annotations

import stat
import zipfile
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from ragbot.rag.exceptions import DocumentProcessingError

if TYPE_CHECKING:
    from pathlib import Path


def validate_office_archive(path: Path, extension: str, *, max_entries: int, max_bytes: int) -> None:
    """Reject malformed/oversized containers without inflating any member."""
    try:
        if max_entries <= 0 or max_bytes <= 0:
            raise ValueError("Invalid archive policy")
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > max_entries:
                raise ValueError("Archive entry limit")
            total = 0
            seen: set[str] = set()
            for item in entries:
                name = item.filename
                parts = PurePosixPath(name.replace("\\", "/"))
                mode = item.external_attr >> 16
                if (
                    not name or "\\" in name or parts.is_absolute()
                    or ".." in parts.parts or ":" in name or name in seen
                    or stat.S_ISLNK(mode) or item.flag_bits & 1
                    or item.file_size < 0
                ):
                    raise ValueError("Invalid archive member")
                seen.add(name)
                total += item.file_size
                if total > max_bytes:
                    raise ValueError("Archive expansion limit")
    except (OSError, ValueError, zipfile.BadZipFile, NotImplementedError):
        raise DocumentProcessingError(
            "Office archive is invalid or exceeds resource limits",
            document_type=extension,
        ) from None
