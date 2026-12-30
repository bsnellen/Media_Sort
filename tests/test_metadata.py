import hashlib
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path

from media_finder.database import MetadataDatabase
from media_finder.exif import read_exif
from media_finder.importer import import_photo_metadata
from media_finder.metadata import read_photo_details
from media_finder.scanner import scan


def _entry(tag, value_type, count, value):
    return struct.pack("<HHI", tag, value_type, count) + value


def _exif_jpeg():
    header = b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
    ifd0 = (
        struct.pack("<H", 2)
        + _entry(0x8769, 4, 1, struct.pack("<I", 38))
        + _entry(0x8825, 4, 1, struct.pack("<I", 56))
        + struct.pack("<I", 0)
    )
    exif_ifd = (
        struct.pack("<H", 1)
        + _entry(0x9003, 2, 20, struct.pack("<I", 110))
        + struct.pack("<I", 0)
    )
    gps_ifd = (
        struct.pack("<H", 4)
        + _entry(0x0001, 2, 2, b"N\0\0\0")
        + _entry(0x0002, 5, 3, struct.pack("<I", 130))
        + _entry(0x0003, 2, 2, b"W\0\0\0")
        + _entry(0x0004, 5, 3, struct.pack("<I", 154))
        + struct.pack("<I", 0)
    )
    date = b"2024:01:02 03:04:05\0"
    latitude = b"".join(
        struct.pack("<II", value, 1) for value in (52, 30, 0)
    )
    longitude = b"".join(
        struct.pack("<II", value, 1) for value in (4, 53, 0)
    )
    tiff = header + ifd0 + exif_ifd + gps_ifd + date + latitude + longitude
    payload = b"Exif\0\0" + tiff
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"


class ExifTests(unittest.TestCase):
    def test_reads_date_and_signed_gps_coordinates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "exif.jpg"
            path.write_bytes(_exif_jpeg())
            details = read_exif(path)

        self.assertEqual(details.date_taken, "2024-01-02T03:04:05")
        self.assertAlmostEqual(details.latitude, 52.5)
        self.assertAlmostEqual(details.longitude, -(4 + 53 / 60))

    def test_unsupported_file_has_empty_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plain.jpg"
            path.write_bytes(b"not a JPEG")
            details = read_photo_details(path)

        self.assertEqual(details.path, path.resolve())
        self.assertEqual(details.md5, hashlib.md5(b"not a JPEG").hexdigest())
        self.assertIsNone(details.date_taken)
        self.assertIsNone(details.latitude)
        self.assertIsNone(details.longitude)


class ImportTests(unittest.TestCase):
    def test_prompts_per_folder_and_stores_only_approved_photos(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            approved = root / "approved"
            declined = root / "declined"
            approved.mkdir()
            declined.mkdir()
            approved_photo = approved / "one.jpg"
            declined_photo = declined / "two.jpg"
            approved_photo.write_bytes(b"approved photo")
            declined_photo.write_bytes(b"declined photo")
            database_path = root / "metadata.db"

            with MetadataDatabase(database_path) as database:
                result = import_photo_metadata(
                    scan(root),
                    database,
                    lambda folder: folder == approved.resolve(),
                )

            self.assertEqual(result.imported, 1)
            self.assertEqual(result.approved_folders, 1)
            self.assertEqual(result.skipped_folders, 1)
            connection = sqlite3.connect(str(database_path))
            rows = connection.execute(
                "SELECT path, folder, date_taken, latitude, longitude, md5 "
                "FROM photo_metadata"
            ).fetchall()
            connection.close()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], str(approved_photo.resolve()))
        self.assertEqual(rows[0][1], str(approved.resolve()))
        self.assertIsNone(rows[0][2])
        self.assertIsNone(rows[0][3])
        self.assertIsNone(rows[0][4])
        self.assertEqual(rows[0][5], hashlib.md5(b"approved photo").hexdigest())

    def test_exif_details_are_stored_in_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            photo = root / "exif.jpg"
            photo.write_bytes(_exif_jpeg())
            database_path = root / "metadata.db"
            with MetadataDatabase(database_path) as database:
                database.store([read_photo_details(photo)])
            connection = sqlite3.connect(str(database_path))
            row = connection.execute(
                "SELECT path, date_taken, latitude, longitude, md5 FROM photo_metadata"
            ).fetchone()
            connection.close()

        self.assertEqual(row[0], str(photo.resolve()))
        self.assertEqual(row[1], "2024-01-02T03:04:05")
        self.assertAlmostEqual(row[2], 52.5)
        self.assertAlmostEqual(row[3], -(4 + 53 / 60))
        self.assertEqual(row[4], hashlib.md5(_exif_jpeg()).hexdigest())

    def test_exif_details_are_upserted_by_absolute_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            photo = root / "exif.jpg"
            photo.write_bytes(_exif_jpeg())
            database_path = root / "metadata.db"
            with MetadataDatabase(database_path) as database:
                database.store([read_photo_details(photo)])
                photo.write_bytes(b"replacement")
                database.store([read_photo_details(photo)])
            connection = sqlite3.connect(str(database_path))
            rows = connection.execute(
                "SELECT path, date_taken, latitude, longitude, md5 FROM photo_metadata"
            ).fetchall()
            connection.close()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], str(photo.resolve()))
        self.assertIsNone(rows[0][1])
        self.assertIsNone(rows[0][2])
        self.assertIsNone(rows[0][3])
        self.assertEqual(rows[0][4], hashlib.md5(b"replacement").hexdigest())


if __name__ == "__main__":
    unittest.main()
