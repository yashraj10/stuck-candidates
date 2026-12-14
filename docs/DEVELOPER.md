# For developers

How to test the tool, how the web version talks to the server, and where everything lives. To get it running first, see [Run it on your computer](RUN_ON_YOUR_COMPUTER.md). For how the parts fit together, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Tests

Run the tests (standard library only, Python 3.9+):

```bash
python3 -m unittest discover -s backend/tests -t backend
```

`make test` does the same. GitHub Actions runs the tests on Python 3.9 and 3.12 for every push and pull request (`.github/workflows/tests.yml`, on Ubuntu 24.04, the last runner image with a Python 3.9 build).

`docs/evidence/` holds the test output, the sample run, a run on a file with every problem at once, and large-file timings. Its [README.md](evidence/README.md) maps each messy case to the test that proves it.

`backend/tests/unit/test_docs.py` keeps the top-level README short and plain for the office manager (300 words or fewer, no code blocks, no technical words, the live site's address), and checks that every relative link in `README.md` and `docs/` points at a file and heading that exist.

## Mutation check

To check that the tests would catch real mistakes, parts of the code were broken on purpose, one at a time, and the tests were run against each break. Every break is caught. The breaks and the tests that catch them are listed in [the evidence README](evidence/README.md#mutation-check) and [the independent review](evidence/independent-review.md).

## Design rules

1. **Nothing is dropped silently.** Every row is on a list, left out for a stated reason, or reported.
2. **Rules live in the settings file**, not in the code. The page's script never works out who is stuck.

## The web requests

| Request | What it does |
|---|---|
| `GET /` | The upload page. |
| `POST /check?as_of=YYYY-MM-DD` | Checks the CSV in the request body and returns the summary page, with each manager's draft inside it. |
| `POST /` | The same as `/check`, in case the host passes on the root instead. |
| `POST /count?as_of=YYYY-MM-DD` | Takes the same file, date and header as `/check` and returns only `{"stuck": N, "on_track": N, "finished": N}`. |

A leading `/api/index` or `/api` is ignored, because Vercel's rewrite may pass on the function's own path. The file name comes in an `X-File-Name` header, so it stays out of the address and the request logs. The as-of date comes from the page, from the user's own clock.

Rules changed on the Rules screen are sent to the server as JSON in an `X-Rules` header (percent-encoded, at most 8,000 bytes), laid over the settings and checked by the same checks as a settings file; a mistake gets a 400 with the checker's message.

Any other address gets a 404, and a request of the wrong kind a 405. Every refusal is a plain page in plain English, never a traceback.

## Size limits

| Limit | Value | What happens |
|---|---|---|
| Upload | 4,000,000 bytes | A file over 4 MB is refused by the page before it is sent, and by the server with a 413 if it gets one. Vercel refuses request bodies over 4.5 MB. |
| Results page | 4,000,000 bytes | A bigger page is shortened in the steps below. |
| Drafts inside the page | 1,000,000 bytes in all | Bigger drafts are left out first. |
| Rows per group when shortened | 200 | Each group on the Data problems and Not stuck screens. |
| `X-Rules` header | 8,000 bytes | The default rules take about 1,500. |
| File kept in the tab for the Rules screen | 1,500,000 bytes | A bigger file is not kept. |

For a big file, the page leaves out the email drafts first (each manager says "Draft not included" instead of the two buttons; run the tool on your computer to get them). If the page is still too big, each group on the Data problems and Not stuck screens shows its first 200 rows and says how many more there are. Only if it is still too big does the list show just the longest-stuck candidates that fit, saying how many were left out. The numbers always count everyone, and the tool on your computer always shows everything.

The limits are set at the top of `backend/stuck_candidates/web/app.py` and `backend/stuck_candidates/render/upload.py`.

## Security policy

- Nothing is stored. The file is checked in memory and forgotten when the page is sent back. Nothing from the file is logged, and an unexpected error shows a plain message, not a traceback.
- Every response carries these headers:
  - `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; connect-src 'self'; form-action 'self'; base-uri 'none'`. The page loads nothing from anywhere else and can only talk to its own server.
  - `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex` and `Cache-Control: no-store`.
- Everything from the file is escaped before it goes into a page or a draft. A name or title that looks like code or a formula is kept as written, shown as plain text and reported.
- The Gmail link carries only the manager's address and the subject, never the candidates' details.
- There is no sign-in. The hosted copy is a demo for made-up data only: see [Known limits](KNOWN_LIMITS.md).

## Why email drafts and a summary page

- **Drafts match what you do today.** You already email each hiring manager. Now the email is written for you, and there is nothing new to learn.
- **The list goes in the email itself.** Each manager reads it where they already work, in their inbox, with nothing to open or download. The summary page is for you, the person running the tool, not for the managers. The list page is only for when someone wants it printed or attached.
- **You stay in control.** The tool never sends anything. You read each draft and decide what goes out.
- **The summary page is the one place to see everything.** One list, longest wait first, shows who needs chasing across all hiring managers, including candidates with no hiring manager, which no single email would show. It also lists every problem in the spreadsheet.
- **It is one file.** It opens in any browser with nothing to install, and it works offline. Without JavaScript it still shows every candidate and every detail; JavaScript only adds the filters, sorting and ticks.

## Project layout

- `stuck.py`: the command. `api/index.py` and `vercel.json`: how Vercel serves the web version.
- `backend/stuck_candidates/`: the code. `core/` reads the file and applies the rules, `render/` makes the summary page, drafts and list pages, `web/` is the web version.
- `backend/config/default.json`: column names, date formats, stuck rules and email addresses.
- `backend/tests/`: tests, with `fixtures/` holding the messy sample files they use. `backend/tools/`: a script that makes large test files.
- `frontend/`: the pages' templates, styles and scripts, placed inside each page when it is made, so every page stays one file.
- `data/sample_export.csv`: the sample export. `docs/`: these pages, `ARCHITECTURE.md` (how the parts fit) and `evidence/`.
- `out/`: results (not kept in git).

## Definition of done and questions for the customer

See [DEFINITION_OF_DONE.md](../DEFINITION_OF_DONE.md).
