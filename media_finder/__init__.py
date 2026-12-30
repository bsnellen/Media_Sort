"""Find media files and optionally import photo metadata."""

from .matching import MediaKind
from .metadata import PhotoDetails, file_md5, read_photo_details
from .scanner import MediaFile, scan

__all__ = [
    "MediaFile",
    "MediaKind",
    "PhotoDetails",
    "file_md5",
    "read_photo_details",
    "scan",
]
__version__ = "0.2.0"
