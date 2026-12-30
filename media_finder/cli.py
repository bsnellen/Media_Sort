"""Command-line interface for the media finder."""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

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
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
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

    if args.json:
        print(render_json(files, root))
    else:
        print(render_text(files, root))
    for exc in errors:
        print(f"warning: {exc}", file=sys.stderr)
    return 0
