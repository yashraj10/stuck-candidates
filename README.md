# Stuck candidates

Turns the weekly applicant export from Discovered into a "stuck candidates" email draft for each hiring manager, plus a summary page for the office manager.

Setup and usage: coming in the next commits. See DEFINITION_OF_DONE.md for what this tool will do.

## Run

```
python3 stuck.py data/sample_export.csv
```

Days are counted from today. To check as if it were another day (for example, to rerun last Monday's check), add `--as-of` with the date written YYYY-MM-DD:

```
python3 stuck.py data/sample_export.csv --as-of 2026-11-30
```

Other options: `--config PATH` uses a different settings file instead of `config/default.json`.

## What counts as stuck

Days are calendar days from the status date to the check date. These rules live in the `stages` section of `config/default.json`, so they can be changed without touching the code.

| Status | Stuck after | If the status date is missing | Reason shown | Suggested next action |
|---|---|---|---|---|
| New candidate | 8 or more days (more than a week) | Not listed; counted as no date | New candidate, not reviewed for more than a week | Review the application and send the assessment |
| Send Assessment | 8 or more days (more than a week) | Not listed; counted as no date | Assessment not completed after more than a week | Check the assessment was sent and remind the candidate |
| Assessment Completed | 3 or more days | Listed as stuck, marked "date missing" | Finished the assessment but nobody has called | Call the candidate |
| Interview Requested | 3 or more days | Listed as stuck, marked "date missing" | Invited to interview but has not booked | Chase the interview booking |
| Interview Scheduled | 8 or more days (more than a week) | Not listed; counted as no date | Interview scheduled more than a week ago, no update since | Confirm the interview happened and update the status |
| Offer Sent | 8 or more days (more than a week) | Not listed; counted as no date | Offer sent more than a week ago, no answer recorded | Follow up on the offer |
| Rejected | Never (closed) | Not listed | | |
| Any other status | 8 or more days (more than a week) | Not listed; counted as no date | In '<status>' for more than a week | Review and move forward or close out |

A status that is not in the settings is checked with the general rule and reported, so nothing is ignored. Statuses, names, emails, jobs and managers are matched without regard to capital letters or extra spaces.

## Test

```
python3 -m unittest discover -s tests -v
```
