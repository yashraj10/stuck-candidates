# Stuck candidates

## What it does

Every Monday, someone spends about two hours going through the applicant spreadsheet from Discovered. They look for candidates who have been waiting too long, then write to each hiring manager about them. This tool does that sorting in a few seconds. It writes one ready-to-check email draft per hiring manager, plus one summary page for you, the office manager.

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

- Files up to 4 MB only. For a bigger file, use the command above (`python3 stuck.py your-export.csv`), which has no size limit.
- Nothing is stored. The file is checked in memory and forgotten when the page is sent back.
- For a big file, the page leaves out the email drafts first (each manager says "Draft not included" instead of the two buttons; run the tool on your computer to get them). If the page is still too big, each group on the Data problems and Not stuck screens shows its first 200 rows and says how many more there are. Only if it is still too big does the list show just the longest-stuck candidates that fit, saying how many were left out. The numbers always count everyone, and the tool on your computer always shows everything.
- A file over 4 MB is refused by the page before it is sent.

**Hosted copy:** https://stuck-candidates-seven.vercel.app/ works the same way with nothing to install. It is open to anyone with the link, so use made-up data only.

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

**Rules.** The rules in use, which you can change: see "Changing the rules on the page" below.

Without JavaScript the four screens show one after another, and the menu links jump to each.

## Changing the rules on the page

The Rules screen shows each stage with four things you can change. The "i" by the title says how days are counted; the "i" by "Finished stage" and "List even with no date" explains each. The "⋯" button by the title holds **Download settings file** and **Back to the original rules**.

- **Stuck after:** whole days, 1 to 365.
- **Finished stage:** switch on for a stage nobody needs chasing in, such as Rejected.
- **List even with no date:** switch on to list a candidate at this stage as stuck even when the status date is missing.
- **Next step:** the step suggested to the hiring manager.

"Any other stage" sets the days for a status the settings do not list.

The page responds as you type. A row you change is marked "Changed". A message appears beside anything that cannot be used (a blank, zero, a decimal or more than 365 days) as soon as you type it, and the rules cannot be applied until it is fixed. While anything differs from the rules in use, a bar stays at the bottom of the window saying how many rules changed, with **Discard changes** (back to the rules in use). It sits below the table, so the last row always scrolls clear of it. "Back to the original rules" goes back to the settings' own.

**In the web version** (`python3 stuck.py --serve`):

- While you change the rules, the bar says how many candidates would be stuck, and how many more or fewer than now ("Checking…" while it asks). Nothing changes until you press **Apply rules**, which you can press as soon as the change is valid. It checks the same file again with the new rules, shows the results, and says at the top how the stuck count changed.
- Rules you apply are kept in this browser and used for every file you check from it. The upload page says when this browser has its own rules, with a link to use the original rules instead.
- To see the count and apply, the page keeps your file in the browser tab until you close it (it is only ever sent back to the same page). A file over 1.5 MB is not kept: your changed rules are then saved and used the next time you upload a file.
- The tool, not the page, decides who is stuck: the page sends your rules with the file and shows the answer.

**On the summary page the command writes** (`summary.html`), the page is a file on your computer and will not change. Change the rules, press **Download settings file** in the bar (it shows no count) to save `stuck-settings.json`, and run the tool again with it:

```bash
python3 stuck.py your-export.csv --config stuck-settings.json
```

**To use your rules on another computer or browser,** download the settings file and use it with `--config` (or `python3 stuck.py --serve --config stuck-settings.json` for the web version). The settings file is the only way to share rules: what the page keeps stays in that one browser.

The reason shown for each stage (such as "New candidate, not yet reviewed") names the situation, not a length of time, so it stays true whatever days you choose. The days waiting are shown beside it. A stage the settings do not list, or one you switch back from finished, shows "Still in" and the stage name.

## Why email drafts and a summary page

- **Drafts match what you do today.** You already email each hiring manager. Now the email is written for you, and there is nothing new to learn.
- **The list goes in the email itself.** Each manager reads it where they already work, in their inbox, with nothing to open or download. The summary page is for you, the person running the tool, not for the managers. The list page is only for when someone wants it printed or attached.
- **You stay in control.** The tool never sends anything. You read each draft and decide what goes out.
- **The summary page is the one place to see everything.** One list, longest wait first, shows who needs chasing across all hiring managers, including candidates with no hiring manager, which no single email would show. It also lists every problem in the spreadsheet.
- **It is one file.** It opens in any browser with nothing to install, and it works offline. Without JavaScript it still shows every candidate and every detail; JavaScript only adds the filters, sorting and ticks.

## What counts as stuck

A candidate is stuck when they have stayed at one status for too long. These rules come from the settings file, `backend/config/default.json`, and can be changed on the summary page's Rules screen (see "Changing the rules on the page").

| Status | Stuck after | If the status date is missing | Suggested next step |
|---|---|---|---|
| New candidate | 8 or more days (more than a week) | Not listed; reported as a problem | Review the application and send the assessment |
| Send Assessment | 8 or more days | Not listed; reported as a problem | Check the assessment was sent and remind the candidate |
| Assessment Completed | 3 or more days | Listed as stuck, marked "date missing" | Call the candidate |
| Interview Requested | 3 or more days | Listed as stuck, marked "date missing" | Chase the interview booking |
| Interview Scheduled | 8 or more days | Not listed; reported as a problem | Confirm the interview happened and update the status |
| Offer Sent | 8 or more days | Not listed; reported as a problem | Follow up on the offer |
| Rejected, Hired, Withdrawn, Offer Accepted, Offer Declined | Never: the application is finished | Not listed | None |
| Any other status | 8 or more days | Not listed; reported as a problem | Review and move forward or close out |

**A status the tool does not know**, such as "On Hold", is stuck after more than a week. It is also listed under Data problems, so you can add it to the settings.

**How days are counted:** calendar days from the status date to the day you run the tool. Weekends count. A status date of 27 November, checked on 30 November, is 3 days.

Capital letters and extra spaces do not matter. "interview requested" and "Interview  Requested" are treated the same.

## Messy spreadsheets

| What is in the spreadsheet | What the tool does | Where you see it |
|---|---|---|
| A blank hiring manager | Keeps the candidate. If stuck, they are in the summary page's list marked "Assign a hiring manager first", not in any email. If another row for the same person and job names exactly one manager, they count as that manager's. | Summary page: the list ("Assign a hiring manager first"), and Data problems |
| A blank or unreadable status date | Keeps the candidate. "Assessment Completed" and "Interview Requested" are still listed, marked "date missing", or "status date unreadable" with the date as written. Others are left out, with the reason. | Summary page: Data problems, and "Not stuck" |
| Dates written in different ways | Reads 2026-11-05, 05 Nov 2026, 11/05/2026, 5 November 2026 and Nov 5, 2026 as the same day. | Nothing to see; dates it cannot read are reported |
| Day-first dates, such as 25/11/2026 | Dates with slashes are read month first (11/25/2026), as in the sample. If a date in the file can only be day first, and none can only be month first, every slash date in that file is read day first. If the file has both kinds, it stays month first and warns you. | Summary page: "Order of day and month in dates" |
| An email that is not an address, such as "n/a" | Treats the email as blank, so people sharing it are not merged. | Summary page: "Emails that are not email addresses" |
| A row with no email | Matches it by name to the one candidate of that name who has an email, and asks you to check. If several do, it keeps the row as a separate person and says so. | Summary page: "Candidates with no email, matched by name" |
| The column headings repeated partway down | Skips that row. | Summary page: "Rows that repeat the column headings" |
| A file separated by semicolons or tabs | Reads it the same as a comma file. A first line such as `sep=;` is understood and skipped. | Nothing to see |
| The same row twice | Counts it once. | Summary page: "Rows that appear twice" |
| Same person, same job, two statuses | Uses the row with the latest date and tells you. | Summary page: "two statuses for the same job" |
| Same person on two jobs | Lists each application with its job, and "Also applying for" names the other job. | The email drafts and the summary page |
| Columns in a different order | Finds each column by its heading, so the order does not matter. | Nothing to see |
| A column the tool does not know | Leaves it out and names it. | Summary page: "Columns the tool does not know" |
| An empty file | Finishes normally and writes no drafts. | Summary page says the file had no candidates |
| A very large file | 10,000 rows take under a second. | Nothing to see |
| A stray quotation mark | Reads on so nobody is lost, and names the row to check. | Summary page: "Rows with an unmatched quotation mark" |
| A name, job title or hiring manager that looks like code or a formula, such as `<b>Ann</b>` or `=HYPERLINK(...)` | Keeps the row exactly as it is and shows the text as plain text, never running it. Asks you to check it in Discovered. | Summary page: "Names or titles that look like code or a formula" |

The promise: every row is on a list, left out for a stated reason, or reported as a problem.

## Changing the settings

All the rules live in `backend/config/default.json`, a plain text file. Open it in any text editor, such as Notepad or TextEdit.

The file uses a format called JSON. Keep every quotation mark, comma and bracket in place. If you break one, the tool says so and stops (see "If something goes wrong").

**Add a hiring manager's email address.** Find `manager_emails` and add the name and address, with a comma between entries:

```json
"manager_emails": {"Dana Wu": "dana.wu@example.com", "Mike Torres": "mike.torres@example.com", "Priya Shah": "priya.shah@example.com"}
```

The name must match the Hiring Manager column. If a manager has no address, their draft is still written, but you fill in the "To" line. The summary page says which address is missing.

**Change a number of days.** Find the status and change `min_days`. This makes "Offer Sent" stuck after 5 days:

```json
{"status": "Offer Sent", "min_days": 5, "reason": "Offer sent, no answer recorded", "action": "Follow up on the offer"},
```

`min_days` means "this many days or more", so 8 means "more than a week". It must be a whole number from 1 to 365, and so must `default_min_days`; anything else stops the tool with a message naming the stage. Keep the `reason` free of a length of time, as above: the days waiting are shown next to it, so it stays true if you change the days later.

**Add a status.** Add a line to the `stages` list, like the others, straight after a line that ends with a comma:

```json
{"status": "Interview Booked", "min_days": 3, "reason": "Interview booked, no update since", "action": "Confirm the interview happened"},
```

**Mark a status as finished.** Rejected, Hired, Withdrawn, Offer Accepted and Offer Declined are already in the settings as finished. If your export uses another one, such as "Not Interested", the tool chases it after a week until you add it. Add a line straight after the "Rejected" line, which already ends with a comma:

```json
    {"status": "Rejected", "closed": true},
    {"status": "Not Interested", "closed": true},
```

The first line above is already in the file; add only the second. Every line in the list ends with a comma, except the last one. So if you add a line at the very end of the list instead, give the line before it a comma and leave yours without one.

**Add a column name.** If your export calls the name column "Applicant", add it to the list under `columns`:

```json
"name": ["Candidate Name", "Name", "Candidate", "Applicant"],
```

**Add a date format.** If your dates look like 24.11.2026, add `"%d.%m.%Y"` to `date_formats`. Here `%d` is the day, `%m` the month number and `%Y` the four-digit year:

```json
"date_formats": ["%Y-%m-%d", "%d %b %Y", "%m/%d/%Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%y", "%d.%m.%Y"],
```

**One settings file per company.** Copy `backend/config/default.json` to a new name, change the copy, then point the tool at it:

```bash
python3 stuck.py path/to/export.csv --config backend/config/acme.json
```

The web version takes it too: `python3 stuck.py --serve --config backend/config/acme.json`.

## If something goes wrong

When the tool cannot run, it prints one message and writes nothing.

| Message | What to do |
|---|---|
| `Could not find the file nope.csv, so nothing was checked.` | Check the file name and where the file is. Drag the file into the Terminal window to fill in its full location. |
| `The file has no 'Status' column, so it cannot be checked. Columns found: Candidate Name, Email, Job Title.` | Export again with the Status column. If it has another name, add that name under `columns` in the settings. |
| `The settings file bad.json is not valid JSON (problem on line 23).` | Open the settings file and look at that line and the one before it. Usually a comma or quotation mark is missing. |
| `The --as-of date '30/11/2026' could not be read; write it like 2026-11-30.` | Write the date as year-month-day. |
| `This looks like an Excel workbook, not a CSV file. In Excel choose Save As, then CSV (comma delimited).` | The file is an Excel workbook with a .csv name. Open it in Excel and save it as CSV. |
| `The folder out/2026-11-30 already has a summary.html that this tool did not write, so nothing was saved; please choose another folder with --out.` | Run again with `--out` and a new folder name, or move that `summary.html` somewhere else first. |

## Known limits

- **There is no job ID in the export.** Two openings with the same title and the same manager look like one job. The "i" by the Rules title says so too.
- **Dates with slashes are read month first unless the file shows otherwise.** In a file where every slash date could be either way, 11/12/2026 is 12 November, not 11 December.
- **Two different people with the same name and no email are treated as one person.** The summary page flags it ("Matched by name only"), so you can check.
- **A manager's address with no dot after the @, such as `dana.wu@example`, is not caught.** Check the addresses in the settings file.
- **A row with a stray quotation mark and a line break inside a value can make one extra row.** That row is reported, so you can check it.
- **"Interview Scheduled" is flagged after a week.** The export has no interview date, so the tool cannot tell whether the interview has happened yet.
- **The tool does not send email.** You send each draft yourself.
- **"Write in Gmail" needs a paste.** Gmail cannot be handed the message itself, so you paste the copied table in after Gmail opens. Some browsers can only copy plain text; then the paste is the plain-text version of the same list. It needs the page's script, so it does not appear when scripts are turned off.
- **The tool does not remember last week's run.** Each run looks only at the file you give it, so there is no week-over-week comparison.
- **"Done" ticks on the summary page are kept in your browser only.** Another computer or browser will not see them, and clearing the browser's data removes them.
- **Rules changed on the page are kept per browser, not per company.** Another computer or browser uses the original rules until you give it the settings file. Clearing the browser's data removes them.
- **The count of how many would be stuck needs a file under 1.5 MB** in the web version. For a bigger file the page saves your rules, and they are used the next time you upload it.
- **Very large files are slow and use a lot of memory.** 100,000 rows take about 7 seconds and about 820 MB of memory, and the summary page is about 164 MB, because it holds each manager's email text and table for "Write in Gmail". 10,000 rows take under a second.
- **On a phone, the Rules screen does not show the explanations for "Finished stage" and "List even with no date".** The table becomes one card per stage with no heading row, so the two "i" icons by those headings are not there. Use a wider screen to read them.
- **The web version is open to anyone who has the link, and is for made-up data only.** It has no sign-in. Files are checked in memory and not stored, but do not upload real candidate data to the hosted copy. Use the tool on your own computer for real exports.

## For developers

Run the tests (standard library only, Python 3.9+):

```bash
python3 -m unittest discover -s backend/tests -t backend
```

`make test` does the same; `make sample` runs the sample export and `make serve` opens the web version. GitHub Actions runs the tests on Python 3.9 and 3.12 for every push and pull request.

`docs/evidence/` holds the test output, the sample run, a run on a file with every problem at once, and large-file timings. Its `README.md` maps each messy case to the test that proves it.

Two design rules:

1. **Nothing is dropped silently.** Every row is on a list, left out for a stated reason, or reported.
2. **Rules live in the settings file**, not in the code. Rules changed on the Rules screen are sent to the server as JSON in an `X-Rules` header (percent-encoded, at most 8,000 bytes), laid over the settings and checked by the same checks as a settings file; a mistake gets a 400 with the checker's message. `POST /count` takes the same file, date and header as `/check` and returns only `{"stuck": N, "on_track": N, "finished": N}`. The page's script never works out who is stuck.

## Definition of done and questions for the customer

See [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md).

## Project layout

- `stuck.py`: the command. `api/index.py` and `vercel.json`: how Vercel serves the web version.
- `backend/stuck_candidates/`: the code. `core/` reads the file and applies the rules, `render/` makes the summary page, drafts and list pages, `web/` is the web version.
- `backend/config/default.json`: column names, date formats, stuck rules and email addresses.
- `backend/tests/`: tests, with `fixtures/` holding the messy sample files they use. `backend/tools/`: a script that makes large test files.
- `frontend/`: the pages' templates, styles and scripts, placed inside each page when it is made, so every page stays one file.
- `data/sample_export.csv`: the sample export. `docs/`: `ARCHITECTURE.md` (how the parts fit) and `evidence/`.
- `out/`: results (not kept in git).
