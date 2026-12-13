"""The web version's own pages: the upload page and the plain message pages (errors and not found)."""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from ..core.config import rules_of
from .summary import SUMMARY_CSS

WRAP_OPEN = '<div class="wrap">'  # the body of the web version's own pages (upload page, messages)
MAX_UPLOAD_BYTES = 4_000_000  # Vercel refuses request bodies over 4.5 MB, so stay under that
MAX_KEPT_FILE_BYTES = 1_500_000  # the upload page keeps a file this size or smaller in the tab, for the Rules screen
SAMPLE = Path(__file__).resolve().parents[3] / "data" / "sample_export.csv"  # data/ at the repository root
SAMPLE_AS_OF = "2026-11-30"
NOTICE = "Demo. Use made-up data only. Your file is checked in memory and is not stored."
TOO_BIG = ("The web version takes files up to 4 MB. For a larger file, run the tool on your computer: download it "
           "from GitHub, then run python3 stuck.py your-export.csv (the README explains each step). It has no size "
           "limit.")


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
