# Architecture

## The tree

```
stuck.py                     the command (adds backend/ to the import path, nothing more)
api/index.py                 the web version on Vercel (the same, then loads the app)
backend/
  stuck_candidates/
    cli.py                   reads the command line, prints the summary, writes the files
    core/                    the engine: no HTML, no HTTP
      config.py              loads and checks the settings, lays page rules over them
      models.py              Row, Issue, StuckItem, StuckResult
      reader.py              reads the CSV export into rows and issues
      rules.py               decides who is stuck, on track or finished
    render/                  turns a result into pages and drafts
      assets.py              reads frontend/ files once and fills templates
      common.py              wording and helpers the pages and drafts share
      drafts.py              the .eml drafts, each manager's table, the list pages
      summary.py             the summary page
      upload.py              the web version's upload and message pages
      writer.py              writes the files into the output folder
    web/                     the web version
      app.py                 the WSGI app: routes, limits, trimming a page to size
      server.py              the local server for --serve
  config/default.json        columns, date formats, stuck rules, email addresses
  tests/                     unit/, integration/, support/ and fixtures/ (messy CSVs)
  tools/make_big_export.py   makes large test files
frontend/
  templates/                 page skeletons with $placeholders (string.Template)
  styles/                    base.css (every page), upload.css (web pages), list.css (list pages)
  scripts/                   summary.js (screens, filters, rules, Write in Gmail), upload.js
data/sample_export.csv       the sample export
docs/                        the technical guides (README.md lists them), this file, and evidence/
                             (test output, sample runs, timings)
```

## How a file becomes pages

1. `stuck.py` or `api/index.py` puts `backend/` on the import path and hands over to `cli.py` or `web/app.py`.
2. `core/config.py` loads the settings; on the web, rules from the page's Rules screen are laid over them and checked the same way.
3. `core/reader.py` reads the CSV into `Row`s, recording an `Issue` for every row it cannot use as it is.
4. `core/rules.py` sorts every row into stuck, on track, finished or left out with a reason.
5. `render/` builds the summary page, a draft and a list page per manager, filling `frontend/templates` with markup it has escaped itself.
6. `render/writer.py` saves them to the output folder, or `web/app.py` returns the summary page with the drafts inside it.

## Two design rules

1. **Nothing is dropped silently.** Every row is on a list, left out for a stated reason, or reported as a problem.
2. **The engine stands alone.** `core/` imports nothing from `render/` or `web/` (a test checks this), and the page's script never decides who is stuck: it sends rules to the server and shows the answer.
