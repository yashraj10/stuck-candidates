# Known limits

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
- **The web version takes files up to 4 MB, and shortens a very big results page.** See [size limits](DEVELOPER.md#size-limits). The tool on your computer has no size limit.
- **On a phone, the Rules screen does not show the explanations for "Finished stage" and "List even with no date".** The table becomes one card per stage with no heading row, so the two "i" icons by those headings are not there. Use a wider screen to read them.
- **The web version is open to anyone who has the link, and is for made-up data only.** It has no sign-in. Files are checked in memory and not stored, but do not upload real candidate data to the hosted copy. Use the tool on your own computer for real exports.

The timings are measured in [the evidence folder](evidence/large-file.txt).
