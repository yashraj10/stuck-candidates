"""Vercel entry point: serves the upload page (stuck_candidates.web.app) for every path; see vercel.json."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # the project root, so stuck_candidates imports

from stuck_candidates.web import app  # noqa: E402  (Vercel loads the top-level name `app`)

__all__ = ["app"]
