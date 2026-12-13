"""A small web page: upload an export and see the summary page. Plain WSGI from the standard library.

The upload is checked in memory and never written to disk. Nothing about a request (its file, file name or
contents) is logged or printed.
"""
from __future__ import annotations

import base64
import json
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .config import ConfigError, apply_rules, load_config, rules_of
from .output import MAIN_OPEN, SUMMARY_CSS, WRAP_OPEN, drafts_for, list_pages_for, render_summary
from .reader import ExportError, read_export_bytes
from .rules import find_stuck

MAX_UPLOAD_BYTES = 4_000_000  # Vercel refuses request bodies over 4.5 MB, so stay under that
MAX_PAGE_BYTES = 4_000_000    # a bigger results page is shortened: see _fit
MAX_GROUP_ROWS = 200          # rows each Data problems or Not stuck group keeps when a page is too big
MAX_INLINE_DRAFT_BYTES = 1_000_000  # drafts bigger than this in all are left out of the page, before the list is cut
MAX_RULES_BYTES = 8_000       # the X-Rules header, percent-encoded; the default rules take about 1,500
MAX_KEPT_FILE_BYTES = 1_500_000  # the upload page keeps a file this size or smaller in the tab, for the Rules screen
SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_export.csv"
SAMPLE_AS_OF = "2026-11-30"
NOTICE = "Demo. Use made-up data only. Your file is checked in memory and is not stored."
TOO_BIG = ("The web version takes files up to 4 MB. For a larger file, run the tool on your computer: download it "
           "from GitHub, then run python3 stuck.py your-export.csv (the README explains each step). It has no size "
           "limit.")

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

# Extra styling for the upload page and the web-only notices, on top of the summary page's.
WEB_CSS = """
.notice{display:inline-block;margin:16px 0 0;padding:6px 14px;border-radius:999px;background:#fff3df;color:#3b2400;
 font-size:var(--s);font-weight:600}
.card{background:#fff;border-radius:18px;box-shadow:0 6px 22px rgba(15,56,51,.13);padding:24px;margin:-56px 0 0;
 position:relative;z-index:1}
.drop{display:block;border:2px dashed #aebbbb;border-radius:14px;padding:32px 16px;text-align:center;cursor:pointer;
 color:var(--ink)} .drop.over,.drop:hover{border-color:var(--teal2);background:var(--wash)}
.drop input{display:block;margin:12px auto 0;font:inherit;font-size:var(--s)} .drop b{display:block;font-size:18px}
.go{display:flex;gap:12px 16px;align-items:center;flex-wrap:wrap;margin-top:20px}
.go label{font-size:var(--s);display:inline-flex;gap:8px;align-items:center}
.go input[type=date]{font:inherit;font-size:var(--s);height:40px;border:2px solid var(--line);border-radius:999px;
 padding:0 14px} #msg{margin:16px 0 0;min-height:1.5em;color:var(--ink)}
.notes{display:grid;gap:6px;margin:0 0 20px;padding:12px 18px;background:#fff7ec;border:1px solid #f3dcbc;
 border-radius:12px;max-width:900px} .notes p{margin:0;color:#4a2f00;font-size:var(--s)} .saved{margin:16px 0 0;color:var(--ink)}
"""

UPLOAD_SCRIPT = r"""
(function(){var D=document,id=function(i){return D.getElementById(i)},file=id('file'),drop=id('drop'),msg=id('msg'),
 chosen=null,saved=id('saved');
function say(t){msg.textContent=t}
function choose(f){chosen=f||null;if(chosen)say('')}
function rules(){try{return localStorage.getItem('stuck-rules')}catch(e){return null}}
// The file is kept in this tab (if small enough) so the Rules screen can count and apply changed rules with it.
// It is only ever sent back to this server, and the browser forgets it when the tab is closed.
function keep(u,name,day){try{sessionStorage.removeItem('stuck-file');if(u.length>""" + str(MAX_KEPT_FILE_BYTES) + r"""){return}
 var s='',i;for(i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));
 sessionStorage.setItem('stuck-file',JSON.stringify({name:name,day:day,data:s}))}catch(e){try{sessionStorage.removeItem('stuck-file')}catch(f){}}}
function send(u,name,day){say('Checking '+name+'...');var h={'Content-Type':'text/csv','X-File-Name':encodeURIComponent(name)},
 r=rules();if(r)h['X-Rules']=encodeURIComponent(r);keep(u,name,day);
 fetch('/check?as_of='+encodeURIComponent(day),
  {method:'POST',body:u,headers:h})
 .then(function(r){return r.text()})
 .then(function(page){D.open();D.write(page);D.close();window.scrollTo(0,0)},
  function(){say('The file could not be sent. Check your internet connection and try again.')})}
function today(){var t=new Date(),two=function(n){return (n<10?'0':'')+n};  // the user's own clock, not the server's
 return t.getFullYear()+'-'+two(t.getMonth()+1)+'-'+two(t.getDate())}
id('asof').value=today();
if(saved){var r=rules(),same;try{same=!r||JSON.stringify(JSON.parse(r))===JSON.stringify(JSON.parse(saved.dataset.rules))}
 catch(e){same=false}saved.hidden=same;
 id('orig').onclick=function(ev){ev.preventDefault();try{localStorage.removeItem('stuck-rules')}catch(e){}saved.hidden=true}}
file.addEventListener('change',function(){choose(file.files[0])});
['dragenter','dragover'].forEach(function(e){drop.addEventListener(e,function(ev){ev.preventDefault();
 drop.classList.add('over')})});
['dragleave','drop'].forEach(function(e){drop.addEventListener(e,function(ev){ev.preventDefault();
 drop.classList.remove('over')})});
drop.addEventListener('drop',function(ev){var fs=ev.dataTransfer.files;if(fs.length){file.files=fs;choose(fs[0])}});
id('go').onclick=function(){if(!chosen){say('Choose a CSV file first, or try the sample file.');return}
 if(!id('asof').value){say('Choose the date to check as of.');return}
 var f=chosen;if(f.size>""" + str(MAX_UPLOAD_BYTES) + r"""){say(id('toobig').textContent);return}
 f.arrayBuffer().then(function(b){send(new Uint8Array(b),f.name,id('asof').value)},
  function(){say('That file could not be read. Try saving it again as CSV.')})};
id('try').onclick=function(){send(new TextEncoder().encode(id('sample').value),'sample_export.csv','""" + SAMPLE_AS_OF + r"""')};
})();
"""


class _Refused(Exception):
    """A request that cannot be checked, with the status and the plain words to answer it with."""

    def __init__(self, status: int, title: str, message: str):
        super().__init__(message)
        self.status, self.title, self.message = status, title, message


def make_app(config_path: Optional[str] = None) -> Callable:
    """A WSGI app that checks uploads with the settings file at `config_path` (config/default.json if None)."""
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
        return page.replace(MAIN_OPEN, MAIN_OPEN + notes, 1).replace("</style>", WEB_CSS + "</style>", 1)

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


def upload_page(config: dict) -> str:
    """The upload page. The bundled sample is in a hidden text box so "Try the sample file" can send it.
    The as-of date is filled in by the page's script from the user's own clock. When this browser has rules saved
    from the Rules screen that differ from the settings' own (`config`), the script says so."""
    sample = escape(SAMPLE.read_text(encoding="utf-8-sig"))
    body = (
        '<header><div><h1>Stuck candidates</h1><p class="def">Upload the applicant export from Discovered (a CSV '
        "file) to see which candidates have waited too long, with an email draft for each hiring manager. "
        "Nothing is sent: you open each draft and send it yourself.</p>"
        f'<p class="notice">{NOTICE}</p></div></header>'
        '<div class="card"><label class="drop" id="drop" for="file"><b>Drop your CSV file here</b>'
        'or choose it<input type="file" id="file" accept=".csv,.tsv,.txt,text/csv"></label>'
        '<div class="go"><label for="asof">Check as of <input type="date" id="asof" required>'
        '</label><button type="button" class="btn cta" id="go">Check the file</button>'
        '<button type="button" class="btn q" id="try">Try the sample file</button></div>'
        f'<p class="saved" id="saved" data-rules="{escape(json.dumps(rules_of(config)))}" hidden>This browser has '
        "its own rules, saved from the Rules screen. They will be used for this check. "
        '<a href="#" id="orig">Use the original rules</a></p>'
        f'<p id="msg" aria-live="polite"></p><p id="toobig" hidden>{escape(TOO_BIG)}</p>'
        "<noscript><p>This page needs JavaScript to send the file. You can also run the tool on your computer: "
        "python3 stuck.py your-export.csv</p></noscript></div>"
        f'<textarea id="sample" hidden aria-hidden="true">{sample}</textarea>'
        f"<script>{UPLOAD_SCRIPT}</script>"
    )
    return _web_page("Stuck candidates: check an export", body)


def _message_page(title: str, message: str, back: bool = False) -> str:
    link = ('<p><a class="btn q" href="/">Check another file</a></p>' if back
            else '<p><a href="/">Go to the upload page</a></p>')
    return _web_page(title, f'<div class="empty"><h1>{escape(title)}</h1><p class="def">{escape(message)}</p></div>'
                            f"{link}")


def _web_page(title: str, body: str) -> str:
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{SUMMARY_CSS}{WEB_CSS}</style></head><body>{WRAP_OPEN}{body}"
        "</div></body></html>\n"
    )


def _respond(start_response: Callable, status: int, page: str, extra: Optional[list] = None,
             content_type: str = "text/html; charset=utf-8") -> list[bytes]:
    body = page.encode("utf-8")
    start_response(STATUS[status], [("Content-Type", content_type),
                                    ("Content-Length", str(len(body))), *HEADERS, *(extra or [])])
    return [body]


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):  # request lines carry the file name; never log them
        pass


def local_server(port: int, config_path: Optional[str] = None) -> WSGIServer:
    """A server for the app on this computer only (127.0.0.1), with the given settings file. Port 0 picks a free
    port."""
    return make_server("127.0.0.1", port, make_app(config_path), handler_class=_QuietHandler)
