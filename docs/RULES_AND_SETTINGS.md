# Rules and settings

What "stuck" means, how messy rows are handled, and how to change the rules: on the page, or in the settings file.

## What counts as stuck

A candidate is stuck when they have stayed at one status for too long. These rules come from the settings file, `backend/config/default.json`, and can be changed on the summary page's Rules screen (see [Changing the rules on the page](#changing-the-rules-on-the-page)).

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
| A very large file | Reads it; see [Known limits](KNOWN_LIMITS.md) for how long it takes. | Nothing to see |
| A stray quotation mark | Reads on so nobody is lost, and names the row to check. | Summary page: "Rows with an unmatched quotation mark" |
| A name, job title or hiring manager that looks like code or a formula, such as `<b>Ann</b>` or `=HYPERLINK(...)` | Keeps the row exactly as it is and shows the text as plain text, never running it. Asks you to check it in Discovered. | Summary page: "Names or titles that look like code or a formula" |

The promise: every row is on a list, left out for a stated reason, or reported as a problem.

## Changing the rules on the page

The Rules screen shows each stage with four things you can change. The "i" by the title says how days are counted; the "i" by "Finished stage" and "List even with no date" explains each. The "⋯" button by the title holds **Download settings file** and **Back to the original rules**.

- **Stuck after:** whole days, 1 to 365.
- **Finished stage:** switch on for a stage nobody needs chasing in, such as Rejected.
- **List even with no date:** switch on to list a candidate at this stage as stuck even when the status date is missing.
- **Next step:** the step suggested to the hiring manager.

"Any other stage" sets the days for a status the settings do not list.

The page responds as you type. A row you change is marked "Changed". A message appears beside anything that cannot be used (a blank, zero, a decimal or more than 365 days) as soon as you type it, and the rules cannot be applied until it is fixed. While anything differs from the rules in use, a bar stays at the bottom of the window saying how many rules changed, with **Discard changes** (back to the rules in use). It sits below the table, so the last row always scrolls clear of it. "Back to the original rules" goes back to the settings' own.

**In the web version** (the hosted site, or `python3 stuck.py --serve`):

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

## Changing the settings

All the rules live in `backend/config/default.json`, a plain text file. Open it in any text editor, such as Notepad or TextEdit.

The file uses a format called JSON. Keep every quotation mark, comma and bracket in place. If you break one, the tool says so and stops (see [If something goes wrong](RUN_ON_YOUR_COMPUTER.md#if-something-goes-wrong)).

### Add a hiring manager's email address

Find `manager_emails` and add the name and address, with a comma between entries:

```json
"manager_emails": {"Dana Wu": "dana.wu@example.com", "Mike Torres": "mike.torres@example.com", "Priya Shah": "priya.shah@example.com"}
```

The name must match the Hiring Manager column. If a manager has no address, their draft is still written, but you fill in the "To" line. The summary page says which address is missing.

### Change a number of days

Find the status and change `min_days`. This makes "Offer Sent" stuck after 5 days:

```json
{"status": "Offer Sent", "min_days": 5, "reason": "Offer sent, no answer recorded", "action": "Follow up on the offer"},
```

`min_days` means "this many days or more", so 8 means "more than a week". It must be a whole number from 1 to 365, and so must `default_min_days`; anything else stops the tool with a message naming the stage. Keep the `reason` free of a length of time, as above: the days waiting are shown next to it, so it stays true if you change the days later.

### Add a status

Add a line to the `stages` list, like the others, straight after a line that ends with a comma:

```json
{"status": "Interview Booked", "min_days": 3, "reason": "Interview booked, no update since", "action": "Confirm the interview happened"},
```

### Mark a status as finished

Rejected, Hired, Withdrawn, Offer Accepted and Offer Declined are already in the settings as finished. If your export uses another one, such as "Not Interested", the tool chases it after a week until you add it. Add a line straight after the "Rejected" line, which already ends with a comma:

```json
    {"status": "Rejected", "closed": true},
    {"status": "Not Interested", "closed": true},
```

The first line above is already in the file; add only the second. Every line in the list ends with a comma, except the last one. So if you add a line at the very end of the list instead, give the line before it a comma and leave yours without one.

### Add a column name

If your export calls the name column "Applicant", add it to the list under `columns`:

```json
"name": ["Candidate Name", "Name", "Candidate", "Applicant"],
```

### Add a date format

If your dates look like 24.11.2026, add `"%d.%m.%Y"` to `date_formats`. Here `%d` is the day, `%m` the month number and `%Y` the four-digit year:

```json
"date_formats": ["%Y-%m-%d", "%d %b %Y", "%m/%d/%Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%y", "%d.%m.%Y"],
```

## One settings file per company

Copy `backend/config/default.json` to a new name, change the copy, then point the tool at it:

```bash
python3 stuck.py path/to/export.csv --config backend/config/acme.json
```

The web version takes it too: `python3 stuck.py --serve --config backend/config/acme.json`.
