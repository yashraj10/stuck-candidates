# Independent review

## What the review was

When the tool was finished, a fresh session was asked to check it as an outsider. That session had not seen the build. It read only the README, the definition of done, this `evidence/` folder (now `docs/evidence/`), the code and the tests. It was told to change nothing. It followed the README on a fresh copy of the repository, then tried to break the tool with messy files, odd settings and deliberate bugs. It wrote down every problem with a file that shows it.

The README path worked first time. The sample ran in under a second and matched the README, and all 148 tests passed in under 2 seconds. The review then found 19 problems: 3 that the planner suspected, and 16 more.

## What it found, and what we did

Each problem was fixed in the same way. The review's file was copied into `backend/tests/fixtures/`, a test was written, the test was run to confirm it failed on the old code, and then the code was fixed. The tests are in `backend/tests/integration/test_review_findings.py`, one test class per finding.

The commits are:

- `20a6765` fix: people merged, listed twice or files deleted
- `9a15e8d` fix: day-first dates, repeated headers and honest counts
- `e5b32d4` fix: read semicolon and tab files, clearer file errors
- the commit that added this file: test: drafts and speed are now proven; docs: review findings

| # | What the review checked | Result | Severity | What happened | Suggested smallest fix | What we did |
|---|---|---|---|---|---|---|
| S1 | Does the tool delete `email-*.eml` files it did not write? | Reproduced | loses data | With `--out` pointed at a folder holding the user's own `email-notes.eml` and `email-from-boss.eml`, both were deleted without a word. An existing `summary.html` was also overwritten. | Delete only files the tool wrote, or refuse a folder it did not create. | Fixed in `20a6765`. Drafts and the summary page now carry a marker. Only marked drafts are replaced. A draft name taken by another file moves to `-2`. A `summary.html` without the marker stops the run before anything is written. |
| S2 | Does a repeated header row become a candidate? | Reproduced | misleads | The headings repeated at row 21 became a candidate called "Candidate Name", with 3 false data problems. One of them invited the office manager to add "Status" to the settings. | Skip the row and say it repeats the headings. | Fixed in `9a15e8d`. The row is skipped: "Row 21 repeats the column headings, so it was skipped." |
| S3 | What happens with a tab- or semicolon-separated file? | Reproduced | confusing | "The file has no 'Status' column", while listing a Status column. | Say the file uses another separator, or detect it. | Fixed in `e5b32d4`. The tool picks comma, semicolon or tab from the header line, so these files read the same as the comma sample. |
| 1 | Are two people with a placeholder email (`n/a`) merged? | Reproduced | loses data | Of three "Walk In" people, one vanished as an "older row", and each of the others was "also applying for" the other's job. | Treat an email with no @ as blank, and report it. | Fixed in `20a6765`. Such an email is left blank and reported, so the three are three people. |
| 2 | Same person and job, with the email filled in on a later row: listed twice? | Reproduced | misleads | Amy Fox appeared twice on Dana Wu's list, with no data problem shown. | Treat the rows as one candidate, or at least report it. | Fixed in `20a6765`. A row with no email is matched by name to the one candidate of that name who has an email, and the match is reported for checking. |
| 3 | Same person and job, with the manager filled in on a later row: on two lists? | Reproduced | misleads | Ben Ray was on Dana Wu's list and on "No hiring manager", each line "also applying for" the same job. | Treat them as one application; the latest row wins and the conflict is reported. | Fixed in `20a6765`. A row with no manager joins the person's application for that job when it has exactly one named manager. Ben Ray is now once, on Dana Wu's list, and the conflict says the manager was taken from the other row. |
| 4 | Two different people with the same name and no email: merged? | Reproduced (follows from the stated rule) | misleads | One "Sam Lee" was shown as replaced, behind a confident explanation. | Say in the message that the match was by name only. | Fixed in `20a6765` as suggested. The rule stays, as the definition of done says, but the message now ends "Matched by name only (no email), so check these are the same person." Listed in the known limits ([docs/KNOWN_LIMITS.md](../KNOWN_LIMITS.md)). |
| 5 | Day-first dates: wrong day counts without a warning? | Reproduced | misleads | 25/11 and 28/11 could not be read, and 05/11 was read as 11 May (203 days). | Warn when some dates only work day first. | Fixed in `9a15e8d`. The order is decided once per file. If some date can only be day first and none only month first, all are read day first and the summary page says so. A file with both kinds stays month first, with a warning. |
| 6 | Finished statuses missing from the default settings? | Reproduced | misleads | A manager was asked to act on someone already hired. | Add Hired and Withdrawn as finished. | Fixed in `20a6765`. Hired, Withdrawn, Offer Accepted and Offer Declined are finished by default. |
| 7 | An unreadable date told to the manager as "date missing"? | Reproduced | confusing | The draft said "date missing" while the spreadsheet showed 31/11/2026. | Say "status date unreadable: 31/11/2026". | Fixed in `9a15e8d` as suggested. |
| 8 | Does the draft count people or applications? | Reproduced | misleads (minor) | Mike Torres's draft said "5 of your candidates", but it was 4 people (Lena Lee twice). | Count people, or say applications. | Fixed in `9a15e8d`. It now says "5 applications from 4 of your candidates" when the two differ, and the same in the subject line. |
| 9 | Do the summary totals add up to the rows in the file? | Reproduced | confusing | The page said 27 rows for a file with 29; the 2 skipped rows were only under Data problems. | Count every row and add a line for skipped rows. | Fixed in `9a15e8d`. Totals on the page and in the terminal start from every data row, with a line for skipped rows. |
| 10 | A settings file saved as "UTF-8 with BOM" (Windows Notepad)? | Reproduced | confusing | "Not valid JSON (problem on line 1)", with nothing on line 1 to fix. | Read the settings as `utf-8-sig`. | Fixed in `e5b32d4` as suggested. |
| 11 | A manager address with no dot after the @? | Reproduced | cosmetic | `dana.wu@example` was used with no warning. | Flag such addresses. | Not fixed: left out of scope for this round of fixes. Listed in the known limits ([docs/KNOWN_LIMITS.md](../KNOWN_LIMITS.md)), so the office manager knows to check the addresses. |
| 12 | An Excel workbook renamed `.csv`? | Reproduced | confusing | A garbage "Columns found" message, or for a tiny file a normal run that found no candidates. | Recognise a workbook and say to Save As CSV. | Fixed in `e5b32d4`: "This looks like an Excel workbook, not a CSV file. In Excel choose Save As, then CSV (comma delimited)." |
| 13 | A `sep=,` first line, as some Excel exports write? | Reproduced | confusing | "Columns found: sep=," and the run stopped. | Skip that line and use its separator. | Fixed in `e5b32d4` as suggested. The header stays row 1, as in Excel. |
| 14 | Does the summary page say that two openings with the same title and manager cannot be told apart, as the definition of done promises? | Reproduced (promise not met) | confusing | Only the README said so. | Add one line to the page. | Fixed in `9a15e8d`. The page's "How 'stuck' is decided" section says so. |
| 15 | Is "10,000 rows take under half a second" proven by a test? | Not proven | misleads (evidence) | A 10-second delay added to the rules did not fail the test, whose limit was 30 seconds, and its comment cited a figure the definition of done does not contain. | Tighten the limit, or reword the claim. | Fixed in the commit that added this file. The limit is now 5 seconds, the comment is gone, and the evidence says the test guards 5 seconds while `large-file.txt` holds the times measured by hand. |
| 16 | Is "every line accounted for" proven for the drafts? | Not proven | misleads (evidence) | Removing the "No job title" group from every draft dropped a stuck candidate from the email, and all 148 tests still passed. | Check each stuck row appears in its manager's draft. | Fixed in the commit that added this file. The shared check now confirms each stuck candidate is in their manager's draft (plain text and HTML), or on the page's "No hiring manager" list. `kitchen_sink.csv` gained a stuck row with a manager and no job title. |

The review also noted four stumbles in the README. Its steps for running the tool have since moved to [docs/RUN_ON_YOUR_COMPUTER.md](../RUN_ON_YOUR_COMPUTER.md), and the settings examples to [docs/RULES_AND_SETTINGS.md](../RULES_AND_SETTINGS.md).

| Stumble | What we did |
|---|---|
| `NOTE.md` is a placeholder | Not changed here: the note is written separately by its author. |
| `--out` is not in the README | Now documented in `docs/RUN_ON_YOUR_COMPUTER.md`, including that the tool only replaces its own files in that folder. |
| `~/Downloads/applicants.csv` does not work in Windows Command Prompt | `docs/RUN_ON_YOUR_COMPUTER.md` now gives `%USERPROFILE%\Downloads\applicants.csv` as well. |
| The settings example for finished statuses needed an extra comma when pasted after "Rejected" | The example now uses another status ("Not Interested"), says to add it straight after the "Rejected" line, and was checked by pasting it exactly as written. Hired and Withdrawn are already in the settings. |

## Things that held up

- **Deliberate bugs the named tests caught:** columns found by position instead of heading, dates with a time attached, duplicates compared by date text instead of the date, and the summary page showing only the first 20 problems per group.
- **Dates:** 29 February in a leap year and not in another, dates with a time zone, two-digit years before 2000, and Excel-style dates such as `20-Feb-28` are all handled or reported, never misread.
- **Running it:** a path with spaces, an apostrophe, an accent and an emoji, run from another folder, works. 10,000 rows through the command took 0.3 seconds.
- **Settings mistakes:** a missing comma, a trailing comma, `min_days: 8.5` and a manager address with a space all give a message that points to the right place.
- **Text from the spreadsheet:** a `<script>` job title, a manager written "Wu, Dana", a manager with a line break inside quotes, and names with quotation marks are all handled safely.
- **Encoding:** a Windows-encoded file with Windows line endings is read, with a warning, and accented names come out right.
- **Counts:** the terminal's count of data problems matches the summary page's.
- **Duplicates:** differences in capital letters and spacing in an email are treated as the same person.

## The two deliberate bugs that were not caught, before and after

The review broke six things on purpose, one at a time, and ran the test said to prove each. Four were caught. These two were not:

| Deliberate bug | Before the fixes | After the fixes |
|---|---|---|
| M3: a 10-second delay added to the rules | Not caught: `tests.test_large_file` (now `tests.integration.test_large_file`) passed in 10.6 seconds | Caught: `test_ten_thousand_rows_accounted_for_in_time` fails |
| M5: every draft silently drops its "No job title" group | Not caught: all 148 tests passed | Caught: 5 tests fail, among them `KitchenSinkTest` and `Finding9TotalsFromEveryRowTest` |

The other four (M1, M2, M4, M6) are still caught.
