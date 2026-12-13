"""Write the summary page, the drafts and the list pages to a folder, replacing only the tool's own files."""
from __future__ import annotations

import email.policy
from email.parser import BytesHeaderParser
from pathlib import Path

from ..core.models import Result
from ..core.reader import Issue, Row
from .common import GENERATOR_META, _unique_slug
from .drafts import DRAFT_HEADER, drafts_for, list_pages_for
from .summary import render_summary

class OutputError(Exception):
    """The output folder cannot be used. The message is shown to the user."""


def write_outputs(
    result: Result, reader_issues: list[Issue], rows: list[Row], out_dir, config: dict, source_name: str
) -> list[Path]:
    """Write summary.html, one email-<slug>.eml and one list-<slug>.html per named manager. Returns the paths:
    summary first, then the drafts, then the list pages, each in the order of the result.

    Only files this tool wrote are replaced: a name taken by someone else's file moves the draft and its page to the
    next free name, and a summary.html the tool did not write stops the run (OutputError) before anything is written.
    """
    out = Path(out_dir)
    summary = out / "summary.html"
    if summary.is_file() and GENERATOR_META not in summary.read_text(encoding="utf-8", errors="replace"):
        raise OutputError(
            f"The folder {out} already has a summary.html that this tool did not write, so nothing was saved; "
            "please choose another folder with --out."
        )
    out.mkdir(parents=True, exist_ok=True)
    slugs: set[str] = set()  # names in use; someone else's email-*.eml or list-*.html keeps its name
    for pattern, own in (("email-*.eml", _is_own_draft), ("list-*.html", _is_own_page)):
        for old in out.glob(pattern):
            if own(old):
                old.unlink()
            else:
                slugs.add(old.stem.split("-", 1)[1])

    eml_paths, page_paths, links, pages = [], [], {}, {}
    for (manager, data), (_, page) in zip(drafts_for(result, config, source_name),
                                          list_pages_for(result, config, source_name)):
        slug = _unique_slug(manager, slugs)
        eml, html_page = out / f"email-{slug}.eml", out / f"list-{slug}.html"
        eml.write_bytes(data)
        html_page.write_text(page, encoding="utf-8")
        eml_paths.append(eml)
        page_paths.append(html_page)
        links[manager], pages[manager] = eml.name, html_page.name
    summary.write_text(render_summary(result, reader_issues, rows, config, source_name, links, page_links=pages),
                       encoding="utf-8")
    return [summary, *eml_paths, *page_paths]


def _is_own_draft(path: Path) -> bool:
    """True when the file is a draft this tool wrote (it carries the X-Stuck-Candidates header)."""
    try:
        with open(path, "rb") as f:
            headers = BytesHeaderParser(policy=email.policy.default).parse(f)
    except OSError:
        return False
    return str(headers.get(DRAFT_HEADER, "")).strip() == "draft"


def _is_own_page(path: Path) -> bool:
    """True when the file is a list page this tool wrote (it carries the generator mark)."""
    try:
        return GENERATOR_META in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
