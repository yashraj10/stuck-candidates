"""A small web page: upload an export and see the summary page. Plain WSGI from the standard library.

The upload is checked in memory and never written to disk. Nothing about a request (its file, file name or
contents) is logged or printed.
"""
from __future__ import annotations

import base64
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .config import ConfigError, load_config
from .output import MAIN_OPEN, SUMMARY_CSS, WRAP_OPEN, drafts_for, render_summary
from .reader import ExportError, read_export_bytes
from .rules import find_stuck

MAX_UPLOAD_BYTES = 4_000_000  # Vercel refuses request bodies over 4.5 MB, so stay under that
MAX_PAGE_BYTES = 4_000_000    # a bigger results page is shortened to the longest-stuck rows that fit
MAX_INLINE_DRAFT_BYTES = 1_000_000  # drafts bigger than this in all are left out of the page, before the list is cut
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
ROUTES = {"/": ("GET", "POST"), "/check": ("POST",)}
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
.webbar{display:flex;gap:8px 16px;align-items:center;flex-wrap:wrap;padding:16px 0}
.webbar p{margin:0;color:var(--ink);font-size:var(--s)}
"""

UPLOAD_SCRIPT = r"""
(function(){var D=document,id=function(i){return D.getElementById(i)},file=id('file'),drop=id('drop'),msg=id('msg'),
 chosen=null;
function say(t){msg.textContent=t}
function choose(f){chosen=f||null;if(chosen)say('')}
function send(body,name,day){say('Checking '+name+'...');
 fetch('/check?as_of='+encodeURIComponent(day),
  {method:'POST',body:body,headers:{'Content-Type':'text/csv','X-File-Name':encodeURIComponent(name)}})
 .then(function(r){return r.text()})
 .then(function(page){D.open();D.write(page);D.close();window.scrollTo(0,0)},
  function(){say('The file could not be sent. Check your internet connection and try again.')})}
function today(){var t=new Date(),two=function(n){return (n<10?'0':'')+n};  // the user's own clock, not the server's
 return t.getFullYear()+'-'+two(t.getMonth()+1)+'-'+two(t.getDate())}
id('asof').value=today();
file.addEventListener('change',function(){choose(file.files[0])});
['dragenter','dragover'].forEach(function(e){drop.addEventListener(e,function(ev){ev.preventDefault();
 drop.classList.add('over')})});
['dragleave','drop'].forEach(function(e){drop.addEventListener(e,function(ev){ev.preventDefault();
 drop.classList.remove('over')})});
drop.addEventListener('drop',function(ev){var fs=ev.dataTransfer.files;if(fs.length){file.files=fs;choose(fs[0])}});
id('go').onclick=function(){if(!chosen){say('Choose a CSV file first, or try the sample file.');return}
 if(!id('asof').value){say('Choose the date to check as of.');return}
 var f=chosen;if(f.size>""" + str(MAX_UPLOAD_BYTES) + r"""){say(id('toobig').textContent);return}
 f.arrayBuffer().then(function(b){send(b,f.name,id('asof').value)},
  function(){say('That file could not be read. Try saving it again as CSV.')})};
id('try').onclick=function(){send(id('sample').value,'sample_export.csv','""" + SAMPLE_AS_OF + r"""')};
})();
"""


def app(environ: dict, start_response: Callable) -> list[bytes]:
    """The WSGI entry point: GET / is the upload page; POST /check (or POST /) checks the uploaded CSV."""
    path, method = _route(environ.get("PATH_INFO") or "/"), environ.get("REQUEST_METHOD", "GET")
    if path is None:
        return _respond(start_response, 404, _message_page("Page not found", "There is nothing at this address."))
    if method not in ROUTES[path]:
        return _respond(start_response, 405, _message_page("Not allowed", "This address does not take that kind of "
                                                           "request."), [("Allow", ", ".join(ROUTES[path]))])
    try:
        if method == "GET":
            return _respond(start_response, 200, upload_page())
        return _check(environ, start_response)
    except Exception:  # never show a traceback or anything from the file; nothing is logged either
        return _respond(start_response, 500, _message_page(
            "Something went wrong", "Something went wrong while checking the file, and nothing was stored; "
                                    "please try again, or run the tool on your computer."))


def _route(path: str) -> Optional[str]:
    """ "/" or "/check" for a known page, else None. A leading /api/index or /api is ignored."""
    for prefix in API_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            path = path[len(prefix):]
            break
    if path in ("", "/"):
        return "/"
    return "/check" if path.endswith("/check") else None


def _check(environ: dict, start_response: Callable) -> list[bytes]:
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > MAX_UPLOAD_BYTES:
        return _too_big(start_response)
    data = environ["wsgi.input"].read(length) if length > 0 else b""
    if len(data) > MAX_UPLOAD_BYTES:  # only if the server passed more than it announced
        return _too_big(start_response)

    query = parse_qs(environ.get("QUERY_STRING", ""))
    # the name comes in a header, so it stays out of the address and out of request logs
    name = " ".join(unquote(environ.get("HTTP_X_FILE_NAME", "")).split())[:200] or "upload.csv"
    as_of_text = (query.get("as_of") or [""])[0]
    if not as_of_text:  # the page sends the date from the user's own clock; the server's may be a day out
        return _respond(start_response, 400, _message_page(
            "No date to check as of", "The check needs the date to check as of; choose it with the date picker.",
            back=True))
    try:
        as_of = datetime.strptime(as_of_text, "%Y-%m-%d").date()
    except ValueError:
        return _respond(start_response, 400, _message_page(
            "The date could not be read", "The as-of date could not be read; choose it again with the date picker.",
            back=True))
    try:
        config = load_config(None)
        rows, reader_issues = read_export_bytes(data, config)
    except (ConfigError, ExportError) as e:
        return _respond(start_response, 400, _message_page("This file cannot be checked", str(e), back=True))

    result = find_stuck(rows, config, as_of)
    links = {manager: "data:message/rfc822;base64," + base64.b64encode(eml).decode("ascii")
             for manager, eml in drafts_for(result, config)}
    drafts_left_out = sum(len(link) for link in links.values()) > MAX_INLINE_DRAFT_BYTES
    if drafts_left_out:  # drafts go first, so the list keeps as many stuck candidates as possible
        links = {}
    total = sum(len(items) for items in result.by_manager.values())

    def render(limit: Optional[int]) -> str:
        page = render_summary(result, reader_issues, rows, config, name, links, list_limit=limit)
        notices = ('<p>Each "Download draft" saves that email draft, for you to open in your mail program and send. '
                   '"Write in Gmail" copies the email text and opens a new Gmail message for you to paste it into.</p>'
                   if links else "")
        if drafts_left_out:
            notices += ("<p><b>This file is too large for the web version to include email drafts; run the tool on "
                        "your computer to get them.</b></p>")
        if limit is not None:
            notices += (f"<p><b>This file has too many stuck candidates for one web page.</b> The list shows the "
                        f"{limit} longest stuck of {total}, and leaves out {total - limit}. Every number counts all "
                        f"{total}. To see the whole list, run the tool on your computer.</p>")
        bar = f'<div class="webbar"><a class="btn q" href="/">Check another file</a>{notices}</div>'
        return page.replace(MAIN_OPEN, MAIN_OPEN + bar, 1).replace("</style>", WEB_CSS + "</style>", 1)

    return _respond(start_response, 200, _fit(render, total))


def _fit(render: Callable[[Optional[int]], str], total: int) -> str:
    """The whole page, or, when it is too big, the page with as many of the longest-stuck rows as fit."""
    page = render(None)
    if _size(page) <= MAX_PAGE_BYTES:
        return page
    empty = _size(render(0))
    per_row = (_size(page) - empty) / total if total else 0
    keep = max(0, int((MAX_PAGE_BYTES - empty) / per_row)) if per_row else 0
    while keep > 0:
        page = render(keep)
        if _size(page) <= MAX_PAGE_BYTES:
            return page
        keep = int(keep * 0.9)
    return render(0)  # even an empty list is too big (a huge file of other rows): show what there is


def _size(page: str) -> int:
    return len(page.encode("utf-8"))


def _too_big(start_response: Callable) -> list[bytes]:
    return _respond(start_response, 413, _message_page(
        "This file is too big for the web version", TOO_BIG, back=True))


def upload_page() -> str:
    """The upload page. The bundled sample is in a hidden text box so "Try the sample file" can send it.
    The as-of date is filled in by the page's script from the user's own clock."""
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


def _respond(start_response: Callable, status: int, page: str, extra: Optional[list] = None) -> list[bytes]:
    body = page.encode("utf-8")
    start_response(STATUS[status], [("Content-Type", "text/html; charset=utf-8"),
                                    ("Content-Length", str(len(body))), *HEADERS, *(extra or [])])
    return [body]


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):  # request lines carry the file name; never log them
        pass


def local_server(port: int) -> WSGIServer:
    """A server for `app` on this computer only (127.0.0.1). Port 0 picks a free port."""
    return make_server("127.0.0.1", port, app, handler_class=_QuietHandler)
