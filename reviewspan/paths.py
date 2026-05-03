"""Filesystem path helpers for Reviewspan."""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_cache_path

APP_NAME = "reviewspan"


def get_cache_dir() -> Path:
    """Return the Reviewspan cache directory."""
    override = os.environ.get("REVIEWSPAN_CACHE_DIR")
    if override:
        return Path(override)
    return user_cache_path(APP_NAME, appauthor=False)


def get_sessions_dir() -> Path:
    """Return the directory holding persisted review sessions."""
    return get_cache_dir() / "sessions"
