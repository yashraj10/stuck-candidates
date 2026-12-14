# Run it on your computer

The [hosted site](../README.md) needs nothing installed. This page is for running the tool on your own computer instead: for real candidate data, for files over 4 MB, or to work on the code.

## Before you start

You need Python 3.9 or newer. Python is free, and nothing else needs to be installed.

To check, open Terminal (Mac) or Command Prompt (Windows) and type:

```bash
python3 --version
```

You should see something like `Python 3.12.4`. Any number from 3.9 up is fine.

- If you see "command not found", download Python from https://www.python.org/downloads/ and install it.
- On Windows the command may be `python` or `py` instead of `python3`. Use whichever one works, everywhere this guide says `python3`.

## Run it

**1. Get the code.** On https://github.com/yashraj10/stuck-candidates, click the green Code button, then Download ZIP, and unzip it. Or, if you have git, copy it with:

```bash
git clone https://github.com/yashraj10/stuck-candidates.git
```

Then go into the folder. (`cd` means "change folder".)

```bash
cd stuck-candidates
```

If you downloaded the ZIP, the folder may be called `stuck-candidates-main` instead.

**2. Run it on the sample file** that comes with the tool:

```bash
python3 stuck.py data/sample_export.csv --as-of 2026-11-30
```

The sample's dates end on 30 November 2026. `--as-of 2026-11-30` tells the tool to count from that day, not from today.

It prints a report. These are the lines to look for:

```
Read data/sample_export.csv
  Rows in the file:     47
  Candidate rows read:  47
  Rows skipped:         0
  Data problems found:  18
...
What happened to each row
  Stuck: 23
  On track: 14
  Finished (for example Rejected): 4
  Exact copy of another row: 1
  Older row, replaced by a newer one: 2
  No status date, so the wait cannot be worked out: 3
...
Files written to out/2026-11-30
  Summary page: out/2026-11-30/summary.html
  Email draft:  out/2026-11-30/email-dana-wu.eml
  Email draft:  out/2026-11-30/email-mike-torres.eml
  List page:    out/2026-11-30/list-dana-wu.html
  List page:    out/2026-11-30/list-mike-torres.html

Open out/2026-11-30/summary.html in your browser, check it, then send each draft.
```

So: 47 rows read, 23 candidates stuck, and 2 email drafts written, each with a list page to print or attach.

**3. Open the summary page.** Double-click `summary.html` in the `out/2026-11-30` folder. Or type this:

```bash
open out/2026-11-30/summary.html
```

On Windows, type `start out\2026-11-30\summary.html` instead. The page opens in your web browser.

## Run it on your own export

Export the applicant list from Discovered as a CSV file (a plain spreadsheet file). Then run:

```bash
python3 stuck.py path/to/export.csv
```

Replace `path/to/export.csv` with where your file is, for example `~/Downloads/applicants.csv` on a Mac. In Windows Command Prompt, write `%USERPROFILE%\Downloads\applicants.csv` instead. Without `--as-of`, the tool counts days up to today.

The results go into a folder named after the date, inside `out`. For example, a run on 14 December 2026 writes to `out/2026-12-14`.

**Choosing the folder.** To put the results somewhere else, add `--out` and a folder name:

```bash
python3 stuck.py path/to/export.csv --out results/acme
```

The tool only replaces its own files in that folder: the summary page, drafts and list pages from an earlier run. Your other files are left alone. If one of your own files is already called, say, `email-dana-wu.eml`, the new draft is saved as `email-dana-wu-2.eml` (and its list page as `list-dana-wu-2.html`). If the folder has a `summary.html` that the tool did not write, it stops, writes nothing, and asks you to choose another folder.

Then:

1. Open `summary.html`. The top shows how many candidates are stuck and the drafts to send; the list below has everyone stuck, longest wait first.
2. Double-click each `email-<name>.eml` file. It opens in your mail program as a new email.
3. Read it, change anything you want, and press Send. The tool never sends anything itself.

If your mail program shows a draft as a received email instead, use Forward, or copy the text into a new email.

If you run the tool twice on the same day, the second run replaces that day's summary page, drafts and list pages. To keep the first set, rename or move that folder before running again.

## Use it in your browser

You can also check a file from a page in your web browser, with nothing written to your computer. Run:

```bash
python3 stuck.py --serve
```

Your browser opens the upload page at http://127.0.0.1:8000/. Drop your CSV file on it (or choose it), pick the date to check as of, and press "Check the file". "Try the sample file" checks the sample export as of 30 November 2026.

The results are the same summary page as above, with the same two buttons for each hiring manager: "Download draft" saves the email draft for you to open and send, and "Write in Gmail" copies the email text and shows how to paste it into a new Gmail message. "Check another file", in the left menu under the file name, takes you back. The page runs on your computer only; press Ctrl+C in the Terminal to stop it. If port 8000 is busy, add `--port 8001`.

The page takes files up to 4 MB, and shortens a very big results page: see [size limits](DEVELOPER.md#size-limits). For a bigger file, use the command above (`python3 stuck.py your-export.csv`), which has no size limit.

## Options

| Option | What it does |
|---|---|
| `--as-of 2026-11-30` | Counts the days up to that date instead of today. Write it as year-month-day. |
| `--out results/acme` | Writes the results to that folder instead of `out/<date>`. |
| `--config my-settings.json` | Uses that settings file instead of `backend/config/default.json`: see [Rules and settings](RULES_AND_SETTINGS.md). It works with `--serve` too. |
| `--serve` | Opens the upload page in your browser instead of checking one file. |
| `--port 8001` | The port for `--serve` (8000 if left out). |

`python3 stuck.py --help` lists them too.

**Shortcuts.** `make test` runs the tests, `make sample` runs the sample export as of 30 November 2026, and `make serve` opens the web version.

## What you get

**One email draft per hiring manager** (`email-dana-wu.eml`, `email-mike-torres.eml`). Each opens with a line of counts by how overdue the candidates are, most urgent first, such as "4 Very late · 1 No date" (a group with nobody in it is left out). Then comes one table, grouped under a heading row for each group ("Very late (4)", then "Late", "Due" and "No date"), with the longest wait first inside each group. The columns are Candidate (name, email and any other job they applied for), Job, Waiting (the days, in the group's colour), Why and Next step. The draft also has a plain-text part with the same counts line, groups and rows in the same order, for mail programs that do not show tables. It ends by naming the file and date the list was made from.

Here is the plain-text part of Mike Torres's draft from the sample. Lena Lee has two stuck applications with him, so it counts 5 applications from 4 people:

```
To: Mike Torres <mike.torres@example.com>
Subject: Stuck candidates: 5 applications from 4 candidates need your attention (as of 30 Nov 2026)

Hello Mike Torres,

5 applications from 4 of your candidates have been waiting longer than they should as of 30 Nov 2026. The most overdue are first.

4 Very late · 1 No date

Very late (4)

- Kai Brown <kai.brown@example.com>
  Job: Plumber
  Waiting: 19 days
  Why: Invited to interview but has not booked
  Next step: Chase the interview booking

- Hana Lee <hana.lee@example.com>
  Job: HVAC Technician
  Waiting: 18 days
  Why: Assessment sent, not yet completed
  Next step: Check the assessment was sent and remind the candidate
...
```

**One list page per hiring manager** (`list-dana-wu.html`, `list-mike-torres.html`). The same counts line and grouped table as the email, as a page on its own, to print or attach. It prints without splitting a candidate across two pages.

**One summary page for you** (`summary.html`). A menu on the left (a bar across the top on a phone) shows the file name and the date it was checked for, then four screens, each with its count: **Stuck**, **Data problems**, **Not stuck** and **Rules**. "Rules" carries a "Changed" tag when the rules in use differ from the settings' own. The browser's back button goes back to the screen before. In the browser version, "Check another file" sits under the file name and takes you back to the upload page.

Each screen says each thing once. Explanations sit behind a small "i" beside a heading: point at it, tab to it or click it to read; Escape or a click elsewhere closes it. Without JavaScript, and when printed, the explanations show in small type under the heading instead.

**Stuck candidates.** The heading gives the count; its "i" says what counts as stuck, with a link to the rules. Three numbers follow: the longest wait, how many have waited twice the usual limit, and how many have no hiring manager. Click a number to show only those candidates; click it again to show everyone. Next comes "Drafts to send", with two buttons for each hiring manager (the "i" beside it explains them):

- **Download draft** opens the email draft file in your mail program (Outlook, Apple Mail and others), ready to check and send.
- **Write in Gmail** is for Gmail in your browser. It copies the email, table and all, and opens a small box beside the button: "Dana Wu's list is copied. In Gmail, click in the message and press Cmd+V (Ctrl+V on Windows)." Press **Open Gmail** in the box for a new Gmail message in a new tab, with the manager's address and the subject filled in and the message empty. Click in the message, paste, check it and send. If the browser cannot copy the table, it copies the plain text instead. If copying is blocked altogether, the box shows the text already selected instead: copy it (Cmd+C, or Ctrl+C on Windows), then press Open Gmail and paste it in. Press Escape or × to close the box. The Gmail link carries only the address and subject, never the candidates' details. If a manager has no address on file, the box says so: type it in the "To" line yourself.
- The **⋯** button beside them holds **Download as a page** (that manager's list page, to print or attach), **Copy … list as text** and **Show only …** for that manager.

Below that is one list of every stuck candidate, the longest wait first, including those with no hiring manager ("Assign a hiring manager first"). Each row shows the stage, why they are stuck, the days waiting with a label ("Very late", "Late", "Due" or "No date"), the assessment score (a dash when there is none) and the next step. The arrow at the end of a row opens the details: email, assessment score, status date, spreadsheet row and any other jobs. You can search, filter by hiring manager, stage or assessment score (80 and above, 60 to 79, below 60, or no score), sort (including "Highest score first") and tick candidates as done. Ticks are kept in your browser only.

**Data problems.** Every problem found in the spreadsheet, grouped under a heading with a count. Nothing is cut short.

**Not stuck.** Every row that is not on the stuck list, one tab per group: On track, Finished, No status date, Older row replaced, Exact copy, No status and Future date (only the groups this file has). The "i" beside each tab says why those rows are not listed; the table shows the spreadsheet row, candidate, role, stage, time in that stage and hiring manager. The "i" by the heading says how the rows add up to the whole file.

**Rules.** The rules in use, which you can change: see [Changing the rules on the page](RULES_AND_SETTINGS.md#changing-the-rules-on-the-page).

Without JavaScript the four screens show one after another, and the menu links jump to each.

## If something goes wrong

When the tool cannot run, it prints one message and writes nothing.

| Message | What to do |
|---|---|
| `Could not find the file nope.csv, so nothing was checked.` | Check the file name and where the file is. Drag the file into the Terminal window to fill in its full location. |
| `The file has no 'Status' column, so it cannot be checked. Columns found: Candidate Name, Email, Job Title.` | Export again with the Status column. If it has another name, add that name under `columns` in the settings ([how](RULES_AND_SETTINGS.md#add-a-column-name)). |
| `The settings file bad.json is not valid JSON (problem on line 23).` | Open the settings file and look at that line and the one before it. Usually a comma or quotation mark is missing. |
| `The --as-of date '30/11/2026' could not be read; write it like 2026-11-30.` | Write the date as year-month-day. |
| `This looks like an Excel workbook, not a CSV file. In Excel choose Save As, then CSV (comma delimited).` | The file is an Excel workbook with a .csv name. Open it in Excel and save it as CSV. |
| `The folder out/2026-11-30 already has a summary.html that this tool did not write, so nothing was saved; please choose another folder with --out.` | Run again with `--out` and a new folder name, or move that `summary.html` somewhere else first. |
