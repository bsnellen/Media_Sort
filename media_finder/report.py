"""Render scan results as text or JSON."""

import json
from pathlib import Path
from typing import List

from .matching import MediaKind
from .scanner import MediaFile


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
        group = [f for f in files if f.kind is kind]
        total = sum(f.size for f in group)
        lines.append(f"\n{kind.value.upper()}S: {len(group)} file(s), {human_size(total)}")
        lines.extend(f"  {f.path}  ({human_size(f.size)})" for f in group)
    lines.append(f"\nTotal: {len(files)} media file(s)")
    return "\n".join(lines)


def render_json(files: List[MediaFile], root: Path) -> str:
    data = {
        "root": str(root),
        "total": len(files),
        "files": [
            {"path": str(f.path), "kind": f.kind.value, "size": f.size}
            for f in files
        ],
    }
    return json.dumps(data, indent=2)
