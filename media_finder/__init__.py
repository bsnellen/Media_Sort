"""Find video and photo files recursively, using only the standard library."""

from .matching import MediaKind
from .scanner import MediaFile, scan

__all__ = ["MediaFile", "MediaKind", "scan"]
__version__ = "0.1.0"
