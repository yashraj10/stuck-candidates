# Definition of done

Written before any code, on 2026-12-12.

## The request, in our words

Every Monday the office manager spends two hours turning a spreadsheet export
into a list of stuck candidates for each hiring manager. The tool should turn
that into one command and a few minutes of checking.

## Done means

Given the weekly CSV export, one command produces:

1. An email draft for each hiring manager listing their stuck candidates, with
   the reason, the number of days stuck and the suggested next action for each.
2. A summary page for the office manager with the totals, the candidates who
   have no hiring manager, and every data problem the tool found.

Every row in the export ends up in exactly one of three places: on a list,
left out for a stated reason (for example, Rejected), or reported as a data
problem. Nothing is dropped silently.

The tool does not crash on blank fields, mixed date formats, duplicates,
reordered or unknown columns, an empty file or a 10,000-row file. A test proves
each of these.

It runs from [docs/RUN_ON_YOUR_COMPUTER.md](docs/RUN_ON_YOUR_COMPUTER.md) (the
README, until the docs were split up) on a clean machine in under 10 minutes,
with Python only and nothing to install.

## What "stuck" means

Days are calendar days from the day the tool is run to the status date.

| Status | Stuck when | Suggested next action |
|---|---|---|
| Assessment Completed | 3 or more days | Call the candidate |
| Interview Requested | 3 or more days | Chase the interview booking |
| New candidate | More than 7 days | Review and send the assessment |
| Send Assessment | More than 7 days | Remind the candidate |
| Interview Scheduled | More than 7 days | Confirm it happened and update the status |
| Offer Sent | More than 7 days | Follow up on the offer |
| Rejected | Never | None |

The first two rows are the cases the customer named ("finished the assessment
but nobody called", "invited to interview but never booked"). The rest cover
"sitting in one status for more than a week". These are defaults in a config
file, so a customer can change them without touching the code.

## Assumptions

- **A job** is identified by its title plus its hiring manager. The export has
  no job ID. Two openings with the same title and the same manager cannot be
  told apart, and the summary page says so.
- **A candidate** is identified by email address, or by name when the email is
  blank.
- **Exact duplicate rows** count once.
- **Same person, same job, two statuses:** the row with the latest date is
  treated as current, and the conflict is reported to the office manager.
- **Same person, two jobs:** they appear under each job, with a note naming the
  other job.
- **No hiring manager:** the candidate goes on an "unassigned" list for the
  office manager.
- **No status date, or one that cannot be read:** the candidate still appears
  when their status is one of the two named cases, marked "date missing". All
  such rows are reported as data problems.
- **Slash dates** such as 11/12/2026 are read as month/day/year. The sample
  supports this: 11/18/2026 and 11/25/2026 can only be month/day.
- **This version writes drafts and does not send email.** The export has no
  email addresses, so they come from the config file.

## Questions we would ask the customer

1. Is each row an application at its current status, or can the export carry
   older rows? When Tara Reyes shows "Offer Sent" on Nov 24 and "New candidate"
   on Nov 30 for the same job, is that a re-application?
2. Can the export include a job ID?
3. Who should receive candidates that have no hiring manager?
4. Are 3 days and 7 days the right limits, and should weekends count?
5. Should a candidate with an old "Offer Sent" or "Interview Scheduled" status
   be chased, or are those usually just not updated?
6. Could the data come straight from Discovered on a schedule, so nobody has to
   export it?
