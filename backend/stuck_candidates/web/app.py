"""A small web page: upload an export and see the summary page. Plain WSGI from the standard library.

The upload is checked in memory and never written to disk. Nothing about a request (its file, file name or
contents) is logged or printed.
"""
from __future__ import annotations

import base64
import json
from collections import Counter
from datetime import datetime
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote

from ..core.config import ConfigError, apply_rules, load_config
from ..core.reader import ExportError, read_export_bytes
from ..core.rules import find_stuck
from ..render.drafts import drafts_for, list_pages_for
from ..render.summary import MAIN_OPEN, render_summary
from ..render.assets import asset
from ..render.upload import MAX_UPLOAD_BYTES, TOO_BIG, _message_page, upload_page

MAX_PAGE_BYTES = 4_000_000    # a bigger results page is shortened: see _fit
MAX_GROUP_ROWS = 200          # rows each Data problems or Not stuck group keeps when a page is too big
MAX_INLINE_DRAFT_BYTES = 1_000_000  # drafts bigger than this in all are left out of the page, before the list is cut
MAX_RULES_BYTES = 8_000       # the X-Rules header, percent-encoded; the default rules take about 1,500
HEADERS = [
    ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                "img-src data:; connect-src 'self'; form-action 'self'; base-uri 'none'"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Robots-Tag", "noindex"),
    ("Cache-Control", "no-store"),
]
STATUS = {200: "200 OK", 400: "400 Bad Request", 404: "404 Not Found", 405: "405 Method Not Allowed",
          413: "413 Payload Too Large", 500: "500 Internal Server Error"}


# a POST to the root is a check too, in case the host passes on the rewrite's destination instead of /check
ROUTES = {"/": ("GET", "POST"), "/check": ("POST",), "/count": ("POST",)}
API_PREFIXES = ("/api/index", "/api")  # Vercel's rewrite may pass the function's own path instead of the original


class _Refused(Exception):
    """A request that cannot be checked, with the status and the plain words to answer it with."""

    def __init__(self, status: int, title: str, message: str):
        super().__init__(message)
        self.status, self.title, self.message = status, title, message


def make_app(config_path: Optional[str] = None) -> Callable:
    """A WSGI app that checks uploads with the settings file at `config_path` (backend/config/default.json if None)."""
    def app(environ: dict, start_response: Callable) -> list[bytes]:
        """GET / is the upload page; POST /check (or POST /) checks the uploaded CSV; POST /count only counts."""
        path, method = _route(environ.get("PATH_INFO") or "/"), environ.get("REQUEST_METHOD", "GET")
        if path is None:
            return _respond(start_response, 404, _message_page("Page not found", "There is nothing at this address."))
        if method not in ROUTES[path]:
            return _respond(start_response, 405, _message_page("Not allowed", "This address does not take that kind "
                                                               "of request."), [("Allow", ", ".join(ROUTES[path]))])
        try:
            if method == "GET":
                return _respond(start_response, 200, upload_page(load_config(config_path)))
            if path == "/count":
                return _count(environ, start_response, config_path)
            return _check(environ, start_response, config_path)
        except _Refused as refused:
            return _respond(start_response, refused.status, _message_page(refused.title, refused.message, back=True))
        except Exception:  # never show a traceback or anything from the file; nothing is logged either
            return _respond(start_response, 500, _message_page(
                "Something went wrong", "Something went wrong while checking the file, and nothing was stored; "
                                        "please try again, or run the tool on your computer."))
    return app


app = make_app()  # the default settings; Vercel loads this name


def _route(path: str) -> Optional[str]:
    """ "/", "/check" or "/count" for a known page, else None. A leading /api/index or /api is ignored."""
    for prefix in API_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            path = path[len(prefix):]
            break
    if path in ("", "/"):
        return "/"
    return "/check" if path.endswith("/check") else "/count" if path.endswith("/count") else None


def _run(environ: dict, config_path: Optional[str]):
    """Read the upload, its date and any rules, and run the usual pipeline on it. Raises _Refused.

    Returns (file name, settings used, default settings, rows, reader issues, result)."""
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > MAX_UPLOAD_BYTES:
        raise _Refused(413, "This file is too big for the web version", TOO_BIG)
    data = environ["wsgi.input"].read(length) if length > 0 else b""
    if len(data) > MAX_UPLOAD_BYTES:  # only if the server passed more than it announced
        raise _Refused(413, "This file is too big for the web version", TOO_BIG)

    query = parse_qs(environ.get("QUERY_STRING", ""))
    # the name comes in a header, so it stays out of the address and out of request logs
    name = " ".join(unquote(environ.get("HTTP_X_FILE_NAME", "")).split())[:200] or "upload.csv"
    as_of_text = (query.get("as_of") or [""])[0]
    if not as_of_text:  # the page sends the date from the user's own clock; the server's may be a day out
        raise _Refused(400, "No date to check as of",
                       "The check needs the date to check as of; choose it with the date picker.")
    try:
        as_of = datetime.strptime(as_of_text, "%Y-%m-%d").date()
    except ValueError:
        raise _Refused(400, "The date could not be read",
                       "The as-of date could not be read; choose it again with the date picker.") from None
    try:
        defaults = load_config(config_path)
    except ConfigError as e:
        raise _Refused(400, "This file cannot be checked", str(e)) from None
    try:
        config = _with_rules(environ.get("HTTP_X_RULES", ""), defaults)
    except ConfigError as e:  # the file is fine; the changed rules are not
        raise _Refused(400, "These rules cannot be used", str(e)) from None
    try:
        rows, reader_issues = read_export_bytes(data, config)
    except ExportError as e:
        raise _Refused(400, "This file cannot be checked", str(e)) from None
    return name, config, defaults, rows, reader_issues, find_stuck(rows, config, as_of)


def _with_rules(header: str, defaults: dict) -> dict:
    """The settings with the rules from the X-Rules header (percent-encoded JSON) laid over them, if it is sent."""
    if not header:
        return defaults
    if len(header) > MAX_RULES_BYTES:
        raise ConfigError("The changed rules are too long to use. Shorten the next steps on the Rules screen, or go "
                          "back to the original rules.")
    try:
        rules = json.loads(unquote(header, errors="strict"))
    except (ValueError, UnicodeDecodeError):
        raise ConfigError("The changed rules could not be read. Open the Rules screen and apply them again, or go "
                          "back to the original rules.") from None
    return apply_rules(defaults, rules)


def _count(environ: dict, start_response: Callable, config_path: Optional[str]) -> list[bytes]:
    """How many are stuck, on track and finished with these rules: numbers only, nothing about anyone."""
    counts = Counter(_run(environ, config_path)[-1].dispositions.values())
    body = json.dumps({"stuck": counts["stuck"], "on_track": counts["on_track"], "finished": counts["closed"]})
    return _respond(start_response, 200, body, content_type="application/json")


def _check(environ: dict, start_response: Callable, config_path: Optional[str]) -> list[bytes]:
    name, config, defaults, rows, reader_issues, result = _run(environ, config_path)
    query = parse_qs(environ.get("QUERY_STRING", ""))
    applied = query.get("applied") == ["1"]
    before = query.get("before", [""])[0]  # how many were stuck before, sent by the Rules screen
    links = {manager: "data:message/rfc822;base64," + base64.b64encode(eml).decode("ascii")
             for manager, eml in drafts_for(result, config, name)}
    pages = {manager: "data:text/html;base64," + base64.b64encode(page.encode("utf-8")).decode("ascii")
             for manager, page in list_pages_for(result, config, name)}
    # each manager's draft, list page and the table "Write in Gmail" copies (about the page's size again) go together
    inline = sum(len(link) for link in links.values()) + 2 * sum(len(link) for link in pages.values())
    drafts_left_out = inline > MAX_INLINE_DRAFT_BYTES
    if drafts_left_out:  # drafts go first, so the list keeps as many stuck candidates as possible
        links, pages = {}, {}
    total = sum(len(items) for items in result.by_manager.values())

    def render(limit: Optional[int], groups: Optional[int] = None) -> str:
        page = render_summary(result, reader_issues, rows, config, name, links, list_limit=limit, defaults=defaults,
                              web=True, group_limit=groups, page_links=pages)
        notices = _applied_notice(total, before) if applied else ""
        if drafts_left_out:
            notices += ("<p><b>This file is too large for the web version to include email drafts; run the tool on "
                        "your computer to get them.</b></p>")
        if groups is not None:
            notices += (f"<p><b>This file is too big to show every row on one web page.</b> Each group on the Data "
                        f"problems and Not stuck screens shows its first {groups}; the command-line tool shows "
                        "all of them.</p>")
        if limit == 0:  # so many other rows (data problems, not stuck) that no stuck row fits
            notices += (f"<p><b>This file is too big for the stuck list to fit on one web page.</b> The list is left "
                        f"out; every number still counts all {total}. To see the list, run the tool on your "
                        "computer.</p>")
        elif limit is not None:
            notices += (f"<p><b>This file has too many stuck candidates for one web page.</b> The list shows the "
                        f"{limit} longest stuck of {total}, and leaves out {total - limit}. Every number counts all "
                        f"{total}. To see the whole list, run the tool on your computer.</p>")
        notes = f'<div class="notes" role="status">{notices}</div>' if notices else ""
        return page.replace(MAIN_OPEN, MAIN_OPEN + notes, 1).replace("</style>", asset("styles/upload.css") + "</style>", 1)

    return _respond(start_response, 200, _fit(render, total))


def _applied_notice(n: int, before: str) -> str:
    """Says the rules were applied and how the stuck count changed (if the count before is a plain number)."""
    stuck = f"{n} {'candidate is' if n == 1 else 'candidates are'} stuck now"
    if before.isdigit() and len(before) <= 9:
        change = n - int(before)
        stuck += (f", {abs(change)} {'more' if change > 0 else 'fewer'} than before" if change else
                  ", the same as before")
    return f"<p><b>Rules applied.</b> {stuck}.</p>"


def _fit(render: Callable[..., str], total: int) -> str:
    """The whole page; when it is too big, each Data problems and Not stuck group cut to its first
    MAX_GROUP_ROWS; when it is still too big, the page with as many of the longest-stuck rows as fit.
    (The drafts are left out before this, in _check.)"""
    page = render(None)
    if _size(page) <= MAX_PAGE_BYTES:
        return page
    page = render(None, MAX_GROUP_ROWS)
    if _size(page) <= MAX_PAGE_BYTES:
        return page
    empty = _size(render(0, MAX_GROUP_ROWS))
    per_row = (_size(page) - empty) / total if total else 0
    keep = max(0, int((MAX_PAGE_BYTES - empty) / per_row)) if per_row else 0
    while keep > 0:
        page = render(keep, MAX_GROUP_ROWS)
        if _size(page) <= MAX_PAGE_BYTES:
            return page
        keep = int(keep * 0.9)
    return render(0, MAX_GROUP_ROWS)  # even an empty list is too big: show what there is


def _size(page: str) -> int:
    return len(page.encode("utf-8"))


def _respond(start_response: Callable, status: int, page: str, extra: Optional[list] = None,
             content_type: str = "text/html; charset=utf-8") -> list[bytes]:
    body = page.encode("utf-8")
    start_response(STATUS[status], [("Content-Type", content_type),
                                    ("Content-Length", str(len(body))), *HEADERS, *(extra or [])])
    return [body]
