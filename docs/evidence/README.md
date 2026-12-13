# Evidence: the tool copes with messy exports

Everything here was made on 2026-12-12 with `--as-of 2026-11-30`. All names and addresses are made up.

## What is in this folder

| File | What it is |
|---|---|
| `tests.txt` | Full output of `python3 -m unittest discover -s backend/tests -t backend -v` |
| `sample-run.txt` | What the command prints for `python3 stuck.py data/sample_export.csv --as-of 2026-11-30` |
| `sample-output/` | The summary page, the two email drafts and the two list pages (`list-<name>.html`, the same table as each email, to print or attach) from that run |
| `kitchen-sink-run.txt` | What the command prints for a file with every problem at once (`backend/tests/fixtures/kitchen_sink.csv`) |
| `kitchen-sink-output/summary.html` | The summary page from that run |
| `large-file.txt` | Commands and timings for 10,000 and 100,000 rows |
| `web-run.txt` | The web version: `backend/tests/integration/test_web.py` output, the status, size, headers and draft links of the sample upload, rules sent in `X-Rules` and the numbers-only `/count`, the routing table, and what the browser showed by hand, including "Write in Gmail" (with the formatted copy), the list pages, Apple Mail and printing, and the Rules screen |
| `independent-review.md` | What an outside review found, and what was done about each finding |

## Each messy case in the brief

Every test below runs the whole tool (read the file, apply the rules, write the drafts and summary page) and checks three things: it did not crash, every line of the file is accounted for, and the office manager is told on the summary page.

| Messy case | What the tool does | Test that proves it | Evidence |
|---|---|---|---|
| No hiring manager | Keeps the candidate. If they are stuck, they are in the summary page's list with "Assign a hiring manager first" (the "with no hiring manager" number filters to them), and are left out of every email draft. The row is listed under Data problems, with a count per job. | `backend/tests/integration/test_messy_input.py` `NoHiringManagerTest` (file `backend/tests/fixtures/messy_rows.csv`) | `sample-output/summary.html`, the list and "Data problems in the spreadsheet" |
| No status date | Keeps the candidate. If they finished the assessment or were invited to interview, they are listed as stuck with "date missing". Otherwise they are named under "Not stuck" as "No status date, so the wait cannot be worked out". An unreadable date is treated the same way, but shown as "status date unreadable" with the date as written. Both are listed under Data problems. | `NoStatusDateTest` (file `backend/tests/fixtures/no_status_date.csv`) | `sample-output/email-mike-torres.eml` (Lena Lee, "date missing") |
| Dates in more than one format | Reads 2026-11-05, 05 Nov 2026, 11/05/2026, 5 November 2026, Nov 5, 2026, November 5, 2026, 11/05/26, and a date with a time attached, all as the same day. Dates it cannot read are reported. | `MixedDateFormatsTest` (file `backend/tests/fixtures/dates.csv`); `KitchenSinkTest.test_dates_with_a_time_and_every_style_are_read` | `kitchen-sink-run.txt` |
| Duplicate candidates | Counts a repeated row once, even if the copy differs only in capital letters, spacing or how the date is written. If the same person has two statuses for the same job, the latest date wins and the office manager is told. | `DuplicateCandidatesTest` (file `backend/tests/fixtures/duplicates.csv`) | `sample-run.txt`, "Rows that appear twice" and "two statuses" |
| Same person applying to two jobs | Lists each application, with its job, and each email draft names the other job ("Also applying for: …"). This is not a data problem, so it is not reported as one. | `SamePersonTwoJobsTest` (file `backend/tests/fixtures/two_jobs.csv`) | `sample-output/email-mike-torres.eml` (Lena Lee, Rosa Lopez) |
| Columns in a different order | Finds the columns by their headings, so the drafts come out exactly the same as for the file in the usual order. | `ColumnOrderTest` (files `backend/tests/fixtures/ordered.csv` and `backend/tests/fixtures/reordered.csv`) | `kitchen-sink-run.txt` (its columns are reordered) |
| A column the tool has never seen | Ignores it, and names it under Data problems. The drafts are the same as without it. | `UnknownColumnTest` (file `backend/tests/fixtures/unknown_column.csv`) | `kitchen-sink-output/summary.html`, "Columns the tool does not know" |
| An empty file | Finishes normally, writes a summary page that says the file had no candidates, and writes no email drafts. The same applies to a file with only headings, or only blank lines. | `EmptyFileTest` in `backend/tests/integration/test_messy_input.py`; `test_empty_file_writes_summary_and_no_drafts` in `backend/tests/integration/test_end_to_end.py` | `tests.txt` |
| A very large file (10,000+ rows) | The test fails if 10,000 rows take more than 5 seconds. Measured by hand: 10,000 rows took 0.74 seconds; 100,000 rows took 7.1 seconds and about 820 MB of memory. The 10,000-row summary page is 16.5 MB (7,257 stuck applications, each with its details, plus each manager's email text and formatted table for "Write in Gmail"); the web version of it is just under its 4 MB limit, with groups of other rows cut to 200 before the list is trimmed. | `backend/tests/integration/test_large_file.py` (file made by `backend/tools/make_big_export.py`) | `large-file.txt` |
| Cases found by the independent review | Placeholder emails, an email or manager filled in on a later row, day-first dates, repeated headings, semicolon and tab files, an Excel workbook named .csv, and the tool's own files in the output folder. See `independent-review.md`. | `backend/tests/integration/test_review_findings.py`, one test class per finding | `independent-review.md` |
| Everything at once | A file of 30 data lines with reordered and unknown columns, three date styles plus a date with a time, unreadable and future dates, blanks, duplicates, a conflict, one person on two jobs, an unknown status, an unmatched quotation mark, a name containing `<b>` and a comma (flagged as looking like code, kept and shown as plain text), and a stuck candidate with a hiring manager but no job title. All 15 kinds of problem are reported and nobody is lost. | `KitchenSinkTest` (file `backend/tests/fixtures/kitchen_sink.csv`) | `kitchen-sink-run.txt`, `kitchen-sink-output/summary.html` |

## How "nobody is lost" is checked

For each file, the tests check that every data line is one of these:

- a candidate row with exactly one outcome: stuck, on track, closed, duplicate, superseded, no date, no status, or dated in the future
- a skipped row (empty, no name and no email, or a repeat of the headings) named in a data problem

They also check that every stuck candidate with a hiring manager is in that manager's email draft, in both the plain-text and the HTML part, and that every stuck candidate, with a hiring manager or not, is in the summary page's list exactly once. And they check that every data problem's message appears on the summary page.

## Mutation check

To check that the tests would catch real mistakes, each of these was broken on purpose, one at a time, and then restored. The independent review ran six more such checks; all six are now caught (see `independent-review.md`). Two more were added with the email table: drafts that drop candidates with no job title, and an email table that does not make the job title safe. Both are caught (`test_email_list.py` and the end-to-end tests).

| Deliberate break | Caught by (examples) |
|---|---|
| Duplicate rows dropped without being counted | `AccountingTest`, `DuplicateCandidatesTest`, `KitchenSinkTest`, `LargeFileTest`, `SampleRunTest` (16 failures) |
| Candidates with no hiring manager left off the summary page | `NoHiringManagerTest`, `test_summary_lists_unassigned_and_each_manager` (2 failures) |
| Data problem messages not made safe for the web page | `test_script_in_source_name_and_issue_is_escaped`, plus every messy-input test (12 failures) |
