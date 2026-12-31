#!/usr/bin/env python3
"""Find media files and store approved media metadata beside this script."""

import argparse
import hashlib
import json
import os
import sqlite3
import struct
import sys
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
DATABASE_PATH = SCRIPT_DIR / "media_metadata.db"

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


@dataclass(frozen=True)
class MediaFile:
    path: Path
    kind: MediaKind
    size: int


@dataclass(frozen=True)
class ExifData:
    date_taken: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


@dataclass(frozen=True)
class PhotoDetails:
    path: Path
    md5: str
    date_taken: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    kind: str = "photo"


@dataclass
class ImportResult:
    imported: int = 0
    approved_folders: int = 0
    skipped_folders: int = 0
    errors: List[str] = field(default_factory=list)


class ExifError(ValueError):
    """Raised when recognized EXIF data is malformed."""


def classify(path: Path) -> Optional[MediaKind]:
    suffix = path.suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return MediaKind.VIDEO
    if suffix in PHOTO_EXTENSIONS:
        return MediaKind.PHOTO
    return None


def scan(
    root: Path,
    on_error: Optional[Callable[[OSError], None]] = None,
) -> Iterable[MediaFile]:
    """Yield media files below root without following symlinks."""
    stack: List[Path] = [Path(root)]
    while stack:
        directory = stack.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        path = Path(entry.path)
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(path)
                        elif entry.is_file(follow_symlinks=False):
                            kind = classify(path)
                            if kind is not None:
                                stat = entry.stat(follow_symlinks=False)
                                yield MediaFile(path, kind, stat.st_size)
                    except OSError as exc:
                        if on_error is not None:
                            on_error(exc)
        except OSError as exc:
            if on_error is not None:
                on_error(exc)


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"


def render_text(files: List[MediaFile], root: Path) -> str:
    lines = [f"Scanning {root}"]
    for kind in MediaKind:
        group = [item for item in files if item.kind is kind]
        total = sum(item.size for item in group)
        lines.append(f"\n{kind.value.upper()}S: {len(group)} file(s), {human_size(total)}")
        lines.extend(f"  {item.path}  ({human_size(item.size)})" for item in group)
    lines.append(f"\nTotal: {len(files)} media file(s)")
    return "\n".join(lines)


def render_json(files: List[MediaFile], root: Path) -> str:
    data = {
        "root": str(root),
        "total": len(files),
        "files": [
            {"path": str(item.path), "kind": item.kind.value, "size": item.size}
            for item in files
        ],
    }
    return json.dumps(data, indent=2)


_VALUE_SIZES = {
    1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1,
    7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
}
_VALUE_FORMATS = {
    1: "B", 3: "H", 4: "I", 6: "b",
    8: "h", 9: "i", 11: "f", 12: "d",
}


class _Tiff:
    def __init__(self, data: bytes):
        self.data = data
        if data[:2] == b"II":
            self.endian = "<"
        elif data[:2] == b"MM":
            self.endian = ">"
        else:
            raise ExifError("not a TIFF byte stream")
        if self._unpack("H", 2) != 42:
            raise ExifError("invalid TIFF header")

    def _unpack(self, fmt: str, offset: int):
        size = struct.calcsize(self.endian + fmt)
        if offset < 0 or offset + size > len(self.data):
            raise ExifError("EXIF value lies outside the file")
        return struct.unpack_from(self.endian + fmt, self.data, offset)[0]

    def _long(self, offset: int) -> int:
        return self._unpack("I", offset)

    def read_ifd(self, offset: int) -> Dict[int, Tuple[int, int, int]]:
        count = self._unpack("H", offset)
        start = offset + 2
        if start + count * 12 + 4 > len(self.data):
            raise ExifError("truncated EXIF directory")
        entries = {}
        for index in range(count):
            entry = start + index * 12
            tag = self._unpack("H", entry)
            value_type = self._unpack("H", entry + 2)
            value_count = self._unpack("I", entry + 4)
            entries[tag] = (value_type, value_count, entry + 8)
        return entries

    def value(self, entry: Tuple[int, int, int]):
        value_type, count, value_offset = entry
        if value_type not in _VALUE_SIZES:
            raise ExifError("unsupported EXIF value type")
        total = _VALUE_SIZES[value_type] * count
        if total > len(self.data):
            raise ExifError("invalid EXIF value size")
        start = value_offset if total <= 4 else self._long(value_offset)
        if start < 0 or start + total > len(self.data):
            raise ExifError("EXIF value lies outside the file")
        raw = self.data[start:start + total]
        if value_type in (2, 7):
            return raw
        if value_type in (5, 10):
            fmt = "I" if value_type == 5 else "i"
            numbers = struct.unpack(self.endian + str(count * 2) + fmt, raw)
            return tuple(zip(numbers[::2], numbers[1::2]))
        fmt = _VALUE_FORMATS[value_type]
        return struct.unpack(self.endian + str(count) + fmt, raw)


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.split(b"\0", 1)[0]
        return value.decode("ascii", "replace").strip()
    return str(value).strip()


def _normalise_date(value) -> Optional[str]:
    text = _text(value)
    if not text:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).isoformat()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return text


def _pointer(tiff: _Tiff, entries, tag: int) -> Optional[int]:
    entry = entries.get(tag)
    if entry is None:
        return None
    values = tiff.value(entry)
    if not values:
        return None
    try:
        return int(values[0])
    except (TypeError, ValueError, OverflowError) as exc:
        raise ExifError("invalid EXIF directory pointer") from exc


def _number(value) -> Optional[float]:
    if isinstance(value, tuple) and len(value) == 2:
        numerator, denominator = value
        if denominator == 0:
            return None
        return numerator / denominator
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _coordinate(
    tiff: _Tiff,
    entries,
    value_tag: int,
    ref_tag: int,
    positive_ref: str,
    negative_ref: str,
) -> Optional[float]:
    if value_tag not in entries:
        return None
    try:
        values = tiff.value(entries[value_tag])
        if not isinstance(values, tuple) or len(values) < 3:
            return None
        parts = [_number(value) for value in values[:3]]
        if any(part is None for part in parts):
            return None
        degrees, minutes, seconds = parts
        coordinate = degrees + minutes / 60 + seconds / 3600
        if ref_tag in entries:
            ref = _text(tiff.value(entries[ref_tag])).upper()
            if ref == negative_ref:
                coordinate = -coordinate
            elif ref != positive_ref:
                return None
        return coordinate
    except (ExifError, TypeError, ValueError, ZeroDivisionError, struct.error):
        return None


def _safe_ifd(tiff: _Tiff, offset: Optional[int]):
    if offset is None:
        return {}
    try:
        return tiff.read_ifd(offset)
    except (ExifError, struct.error):
        return {}


def parse_tiff(data: bytes) -> ExifData:
    """Parse an EXIF payload starting with a TIFF header."""
    tiff = _Tiff(data)
    ifd0 = tiff.read_ifd(tiff._long(4))
    exif_ifd = _safe_ifd(tiff, _pointer(tiff, ifd0, 0x8769))
    gps_ifd = _safe_ifd(tiff, _pointer(tiff, ifd0, 0x8825))
    date_taken = None
    for tag in (0x9003, 0x9004):
        if tag in exif_ifd:
            try:
                date_taken = _normalise_date(tiff.value(exif_ifd[tag]))
            except (ExifError, struct.error):
                date_taken = None
            if date_taken:
                break
    if date_taken is None and 0x0132 in ifd0:
        try:
            date_taken = _normalise_date(tiff.value(ifd0[0x0132]))
        except (ExifError, struct.error):
            date_taken = None
    latitude = _coordinate(tiff, gps_ifd, 0x0002, 0x0001, "N", "S")
    longitude = _coordinate(tiff, gps_ifd, 0x0004, 0x0003, "E", "W")
    if latitude is not None and not -90 <= latitude <= 90:
        latitude = None
    if longitude is not None and not -180 <= longitude <= 180:
        longitude = None
    return ExifData(date_taken, latitude, longitude)


def _jpeg_exif(stream) -> Optional[bytes]:
    if stream.read(2) != b"\xff\xd8":
        return None
    while True:
        prefix = stream.read(1)
        if not prefix:
            return None
        if prefix != b"\xff":
            raise ExifError("invalid JPEG marker")
        marker = stream.read(1)
        while marker == b"\xff":
            marker = stream.read(1)
        if not marker:
            return None
        marker_value = marker[0]
        if marker_value == 0x01 or marker_value == 0xD8 or 0xD0 <= marker_value <= 0xD7:
            continue
        if marker_value in (0xD9, 0xDA):
            return None
        length_bytes = stream.read(2)
        if len(length_bytes) != 2:
            raise ExifError("truncated JPEG segment")
        length = struct.unpack(">H", length_bytes)[0]
        if length < 2:
            raise ExifError("invalid JPEG segment length")
        payload_length = length - 2
        if marker_value == 0xE1:
            payload = stream.read(payload_length)
            if len(payload) != payload_length:
                raise ExifError("truncated JPEG APP1 segment")
            if payload.startswith(b"Exif\0\0"):
                return payload[6:]
        else:
            stream.seek(payload_length, 1)


def _read_exif_payload(path: Path) -> Optional[bytes]:
    with path.open("rb") as stream:
        header = stream.read(4)
        if header[:2] in (b"II", b"MM"):
            stream.seek(0)
            return stream.read()
        stream.seek(0)
        return _jpeg_exif(stream)


def read_exif(path: Path) -> ExifData:
    """Return available EXIF fields, or empty fields for unsupported files."""
    payload = _read_exif_payload(Path(path))
    if payload is None:
        return ExifData()
    try:
        return parse_tiff(payload)
    except (IndexError, struct.error, OverflowError) as exc:
        raise ExifError("malformed EXIF data") from exc


def file_md5(path: Path) -> str:
    """Hash a file without loading it all into memory."""
    digest = hashlib.md5()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_media_details(path: Path, kind: MediaKind) -> PhotoDetails:
    """Read a media file's absolute path, kind, EXIF fields, and MD5 digest."""
    exact_path = Path(path).expanduser().resolve()
    if kind is MediaKind.PHOTO:
        try:
            exif = read_exif(exact_path)
        except ExifError:
            exif = ExifData()
    else:
        exif = ExifData()
    return PhotoDetails(
        path=exact_path,
        md5=file_md5(exact_path),
        date_taken=exif.date_taken,
        latitude=exif.latitude,
        longitude=exif.longitude,
        kind=kind.value,
    )


def read_photo_details(path: Path) -> PhotoDetails:
    """Read a photo's absolute path, EXIF fields, and MD5 digest."""
    return read_media_details(path, MediaKind.PHOTO)


def open_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path))
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS photo_metadata (
                path TEXT PRIMARY KEY,
                folder TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'photo',
                date_taken TEXT,
                latitude REAL,
                longitude REAL,
                md5 TEXT NOT NULL
            )
            """
        )
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(photo_metadata)")
        }
        if "kind" not in columns:
            connection.execute(
                "ALTER TABLE photo_metadata "
                "ADD COLUMN kind TEXT NOT NULL DEFAULT 'photo'"
            )
        connection.commit()
    except Exception:
        connection.close()
        raise
    return connection


def store_details(connection: sqlite3.Connection, details: Iterable[PhotoDetails]) -> int:
    rows = [
        (
            str(item.path), str(item.path.parent), item.kind, item.date_taken,
            item.latitude, item.longitude, item.md5,
        )
        for item in details
    ]
    with connection:
        connection.executemany(
            """
            INSERT INTO photo_metadata
                (path, folder, kind, date_taken, latitude, longitude, md5)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                folder = excluded.folder,
                kind = excluded.kind,
                date_taken = excluded.date_taken,
                latitude = excluded.latitude,
                longitude = excluded.longitude,
                md5 = excluded.md5
            """,
            rows,
        )
    return len(rows)


def import_photo_metadata(
    files: Iterable[MediaFile],
    confirm: Callable[[Path], bool],
    database_path: Path,
    include_videos: bool = False,
) -> ImportResult:
    """Import approved photos, or all media when include_videos is true."""
    folders: Dict[Path, List[MediaFile]] = {}
    for media_file in files:
        if include_videos or media_file.kind is MediaKind.PHOTO:
            folder = media_file.path.parent.resolve()
            folders.setdefault(folder, []).append(media_file)

    result = ImportResult()
    connection = None
    try:
        for folder in sorted(folders, key=str):
            if not include_videos and not confirm(folder):
                result.skipped_folders += 1
                continue
            result.approved_folders += 1
            details = []
            for media_file in sorted(folders[folder], key=lambda item: str(item.path)):
                try:
                    details.append(read_media_details(media_file.path, media_file.kind))
                except (OSError, ValueError) as exc:
                    result.errors.append(f"{media_file.path}: {exc}")
            if details:
                if connection is None:
                    connection = open_database(database_path)
                result.imported += store_details(connection, details)
    finally:
        if connection is not None:
            connection.close()
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find media files and store media metadata in media_metadata.db beside this script."
    )
    parser.add_argument(
        "root", type=Path, nargs="?", default=SCRIPT_DIR,
        help="Directory to scan recursively (default: the script directory).",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    parser.add_argument(
        "--kind", choices=[kind.value for kind in MediaKind],
        help="Only include files of this media type.",
    )
    parser.add_argument(
        "--list-only", action="store_true",
        help="Only list files; do not prompt or create the database.",
    )
    confirmation = parser.add_mutually_exclusive_group()
    confirmation.add_argument(
        "--all", "--all-media", dest="all_media", action="store_true",
        help="Add all scanned video and photo files without folder prompts.",
    )
    confirmation.add_argument("--yes", action="store_true", help="Approve every photo folder.")
    confirmation.add_argument("--no", action="store_true", help="Decline every photo folder.")
    return parser


def confirm_folder(folder: Path) -> bool:
    print(f"Store EXIF/GPS metadata for {folder}? [y/N] ", end="", file=sys.stderr, flush=True)
    answer = sys.stdin.readline()
    if not answer:
        print(file=sys.stderr)
        return False
    return answer.strip().lower() in ("y", "yes")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_only and (args.yes or args.no or args.all_media):
        parser.error("--yes, --no, and --all cannot be used with --list-only")
    root = args.root.expanduser()
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    errors: List[OSError] = []
    files = list(scan(root, on_error=errors.append))
    if args.kind:
        wanted = MediaKind(args.kind)
        files = [item for item in files if item.kind is wanted]
    files.sort(key=lambda item: str(item.path))

    if not args.list_only:
        if args.all_media:
            confirm = lambda folder: True
        elif args.yes:
            confirm = lambda folder: True
        elif args.no:
            confirm = lambda folder: False
        else:
            confirm = confirm_folder
        try:
            result = import_photo_metadata(
                files, confirm, DATABASE_PATH, include_videos=args.all_media
            )
        except (OSError, sqlite3.Error) as exc:
            print(f"error: could not update metadata database: {exc}", file=sys.stderr)
            return 1
        for error in result.errors:
            print(f"warning: {error}", file=sys.stderr)
        print(
            f"Metadata: {result.imported} file(s) stored; "
            f"{result.skipped_folders} folder(s) skipped; database: {DATABASE_PATH}",
            file=sys.stderr,
        )

    if args.json:
        print(render_json(files, root))
    else:
        print(render_text(files, root))
    for exc in errors:
        print(f"warning: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
