"""Per-folder confirmation and photo metadata imports."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List

from .database import MetadataDatabase
from .matching import MediaKind
from .metadata import read_photo_details
from .scanner import MediaFile


@dataclass
class ImportResult:
    imported: int = 0
    approved_folders: int = 0
    skipped_folders: int = 0
    errors: List[str] = field(default_factory=list)


def import_photo_metadata(
    files: Iterable[MediaFile],
    database: MetadataDatabase,
    confirm: Callable[[Path], bool],
) -> ImportResult:
    """Import photos only from folders approved by confirm."""
    folders: Dict[Path, List[MediaFile]] = {}
    for media_file in files:
        if media_file.kind is MediaKind.PHOTO:
            folder = media_file.path.parent.resolve()
            folders.setdefault(folder, []).append(media_file)

    result = ImportResult()
    for folder in sorted(folders, key=str):
        if not confirm(folder):
            result.skipped_folders += 1
            continue
        result.approved_folders += 1
        details = []
        for media_file in sorted(folders[folder], key=lambda item: str(item.path)):
            try:
                details.append(read_photo_details(media_file.path))
            except (OSError, ValueError) as exc:
                result.errors.append(f"{media_file.path}: {exc}")
        result.imported += database.store(details)
    return result
