"""Extract and hash photo metadata for database imports."""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .exif import ExifData, ExifError, read_exif


@dataclass(frozen=True)
class PhotoDetails:
    path: Path
    md5: str
    date_taken: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


def file_md5(path: Path) -> str:
    """Hash a file without loading it all into memory."""
    digest = hashlib.md5()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_photo_details(path: Path) -> PhotoDetails:
    """Read a photo's absolute path, EXIF fields, and MD5 digest."""
    exact_path = Path(path).expanduser().resolve()
    try:
        exif = read_exif(exact_path)
    except ExifError:
        exif = ExifData()
    return PhotoDetails(
        path=exact_path,
        md5=file_md5(exact_path),
        date_taken=exif.date_taken,
        latitude=exif.latitude,
        longitude=exif.longitude,
    )
