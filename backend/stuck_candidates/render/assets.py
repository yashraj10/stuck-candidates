"""The page files in frontend/ (templates, styles, scripts), read once and kept.

Every page stays one self-contained file: these files are placed inline when a page is built. Templates use
string.Template placeholders ($name); the code fills them with markup it has built and escaped itself.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from string import Template

FRONTEND = Path(__file__).resolve().parents[3] / "frontend"  # frontend/ at the repository root


class AssetError(Exception):
    """A page file is missing from frontend/. The message is shown to the user."""


@lru_cache(maxsize=None)
def asset(name: str) -> str:
    """The text of frontend/<name>, for example "styles/base.css"."""
    try:
        return (FRONTEND / name).read_text(encoding="utf-8")
    except OSError:
        raise AssetError(f"The tool could not run: the page file frontend/{name} is missing. Download the tool "
                         "again, with its frontend folder.") from None


def fill(name: str, **values: object) -> str:
    """frontend/<name> with each $placeholder replaced. Every value must already be safe to place in the page."""
    return Template(asset(name)).substitute(values)
