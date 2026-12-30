"""Classify files by media type based on their extension."""

from enum import Enum
from pathlib import Path
from typing import Optional

VIDEO_EXTENSIONS = frozenset({
    ".3gp", ".avi", ".flv", ".m4v", ".mkv", ".mov", ".mp4", ".mpg",
    ".mpeg", ".ogv", ".ts", ".webm", ".wmv",
})

PHOTO_EXTENSIONS = frozenset({
    ".arw", ".bmp", ".cr2", ".dng", ".gif", ".heic", ".heif", ".jpeg",
    ".jpg", ".nef", ".png", ".raw", ".tif", ".tiff", ".webp",
})


class MediaKind(Enum):
    VIDEO = "video"
    PHOTO = "photo"


def classify(path: Path) -> Optional[MediaKind]:
    """Return the media kind for a path, or None if it is not a media file."""
    suffix = path.suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return MediaKind.VIDEO
    if suffix in PHOTO_EXTENSIONS:
        return MediaKind.PHOTO
    return None
