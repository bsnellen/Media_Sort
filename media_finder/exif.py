"""Read date-taken and GPS fields from JPEG and TIFF EXIF data."""

import struct
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class ExifData:
    date_taken: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class ExifError(ValueError):
    """Raised when recognized EXIF data is malformed."""


_VALUE_SIZES = {
    1: 1,
    2: 1,
    3: 2,
    4: 4,
    5: 8,
    6: 1,
    7: 1,
    8: 2,
    9: 4,
    10: 8,
    11: 4,
    12: 8,
}
_VALUE_FORMATS = {
    1: "B",
    3: "H",
    4: "I",
    6: "b",
    8: "h",
    9: "i",
    11: "f",
    12: "d",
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
        if total <= 4:
            start = value_offset
        else:
            start = self._long(value_offset)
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
    except (ExifError, TypeError, ValueError, ZeroDivisionError):
        return None


def _safe_ifd(tiff: _Tiff, offset: Optional[int]):
    if offset is None:
        return {}
    try:
        return tiff.read_ifd(offset)
    except ExifError:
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
            except ExifError:
                date_taken = None
            if date_taken:
                break
    if date_taken is None and 0x0132 in ifd0:
        try:
            date_taken = _normalise_date(tiff.value(ifd0[0x0132]))
        except ExifError:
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
