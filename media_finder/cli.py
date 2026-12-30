"""Command-line interface for the media finder."""

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import List, Optional

from .database import MetadataDatabase
from .importer import import_photo_metadata
from .matching import MediaKind
from .report import render_json, render_text
from .scanner import scan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="media_finder",
        description="Find video and photo files recursively.",
    )
    parser.add_argument("root", type=Path, help="Directory to scan recursively.")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    parser.add_argument(
        "--kind",
        choices=[kind.value for kind in MediaKind],
        help="Only include files of this media type.",
    )
    parser.add_argument(
        "--database",
        "--db",
        type=Path,
        help="Store photo EXIF/GPS metadata in this SQLite database, asking per folder.",
    )
    confirmation = parser.add_mutually_exclusive_group()
    confirmation.add_argument(
        "--yes",
        action="store_true",
        help="Approve every folder without prompting (requires --database).",
    )
    confirmation.add_argument(
        "--no",
        action="store_true",
        help="Decline every folder without prompting (requires --database).",
    )
    return parser


def _confirm_folder(folder: Path) -> bool:
    print(
        f"Store EXIF/GPS metadata for {folder}? [y/N] ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    answer = sys.stdin.readline()
    if not answer:
        print(file=sys.stderr)
        return False
    return answer.strip().lower() in ("y", "yes")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if (args.yes or args.no) and args.database is None:
        parser.error("--yes and --no require --database")
    root = args.root.expanduser()
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    errors: List[OSError] = []
    files = list(scan(root, on_error=errors.append))
    if args.kind:
        wanted = MediaKind(args.kind)
        files = [f for f in files if f.kind is wanted]
    files.sort(key=lambda f: str(f.path))

    if args.database is not None:
        if args.yes:
            confirm = lambda folder: True
        elif args.no:
            confirm = lambda folder: False
        else:
            confirm = _confirm_folder
        try:
            with MetadataDatabase(args.database) as database:
                result = import_photo_metadata(files, database, confirm)
        except (OSError, sqlite3.Error) as exc:
            print(f"error: could not update metadata database: {exc}", file=sys.stderr)
            return 1
        for error in result.errors:
            print(f"warning: {error}", file=sys.stderr)
        print(
            f"Metadata: {result.imported} photo(s) stored; "
            f"{result.skipped_folders} folder(s) skipped.",
            file=sys.stderr,
        )

    if args.json:
        print(render_json(files, root))
    else:
        print(render_text(files, root))
    for exc in errors:
        print(f"warning: {exc}", file=sys.stderr)
    return 0
