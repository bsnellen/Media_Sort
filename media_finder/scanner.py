"""Recursive directory traversal that yields media files."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, List, Optional

from .matching import MediaKind, classify


@dataclass
class MediaFile:
    path: Path
    kind: MediaKind
    size: int


def scan(
    root: Path,
    on_error: Optional[Callable[[OSError], None]] = None,
) -> Iterator[MediaFile]:
    """Yield every media file under root, without following symlinks.

    Unreadable directories or files are skipped and reported via on_error.
    """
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
                                yield MediaFile(path=path, kind=kind, size=stat.st_size)
                    except OSError as exc:
                        if on_error is not None:
                            on_error(exc)
        except OSError as exc:
            if on_error is not None:
                on_error(exc)
