"""The web version's own pages: the upload page and the plain message pages (errors and not found).
Their markup is in frontend/templates/upload.html and message.html, their styles in frontend/styles/base.css and
upload.css, and the upload page's script in frontend/scripts/upload.js."""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from ..core.config import rules_of
from .assets import asset, fill

MAX_UPLOAD_BYTES = 4_000_000  # Vercel refuses request bodies over 4.5 MB, so stay under that
MAX_KEPT_FILE_BYTES = 1_500_000  # the upload page keeps a file this size or smaller in the tab, for the Rules screen
SAMPLE = Path(__file__).resolve().parents[3] / "data" / "sample_export.csv"  # data/ at the repository root
SAMPLE_AS_OF = "2026-11-30"
TOO_BIG = ("The web version takes files up to 4 MB. For a larger file, run the tool on your computer: download it "
           "from GitHub, then run python3 stuck.py your-export.csv (docs/RUN_ON_YOUR_COMPUTER.md explains each "
           "step). It has no size limit.")


def upload_page(config: dict) -> str:
    """The upload page. The bundled sample is in a hidden text box so "Try the sample file" can send it.
    The as-of date is filled in by the page's script from the user's own clock. When this browser has rules saved
    from the Rules screen that differ from the settings' own (`config`), the script says so."""
    script = fill("scripts/upload.js", max_kept_bytes=MAX_KEPT_FILE_BYTES, max_upload_bytes=MAX_UPLOAD_BYTES,
                  sample_as_of=SAMPLE_AS_OF)
    return fill("templates/upload.html", style=_style(), rules=escape(json.dumps(rules_of(config))),
                too_big=escape(TOO_BIG), sample=escape(SAMPLE.read_text(encoding="utf-8-sig")), script=script)


def _message_page(title: str, message: str, back: bool = False) -> str:
    link = ('<p><a class="btn q" href="/">Check another file</a></p>' if back
            else '<p><a href="/">Go to the upload page</a></p>')
    return fill("templates/message.html", title=escape(title), style=_style(), message=escape(message), link=link)


def _style() -> str:
    """The summary page's stylesheet with the upload page's on top."""
    return asset("styles/base.css") + asset("styles/upload.css")
