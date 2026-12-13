# What I would build next, and what is reusable

## What I would build next

1. **Remove the manual export.** Someone downloading a CSV every week is the weakest
   step: it gets skipped on a busy week, and the file is where most of the data problems
   come from. I would read the data straight from Discovered on a schedule. That would
   also give a real job ID, so the tool could stop treating "title plus hiring manager"
   as a job.
2. **Send after one approval.** Today the tool writes drafts and never sends. The next
   step is one screen where the office manager checks the lists and approves them, and
   each manager then gets their email.
3. **Remember last week.** Each run starts from nothing. With a small history the list
   could show who is new, who has been on it three weeks running, and who was cleared.
   That is also how we would know whether the lists are working.
4. **Confirm the rules with the customer.** Three days and "more than a week" are my
   reading of the request. I would check those, whether weekends count, and who owns
   candidates that have no hiring manager.

## What is reusable for 200 other customers

- **One settings file per customer.** Stages, day limits, column names and date formats
  live in a settings file, not in the code. A new customer is a new file, and the Rules
  screen lets them change the limits themselves.
- **The reader.** Every customer's export will be messy in its own way. The reader
  handles reordered and extra columns, mixed dates, duplicates and odd encodings, and
  reports each problem with its row number.
- **The accounting rule and its tests.** Every row ends up on a list, is left off for a
  stated reason, or is reported as a data problem. The tests check that on any file, so
  they can be pointed at a new customer's export on day one.
- **The feature itself.** If one customer needs a weekly stuck list, most do. The better
  home for this is inside Discovered as a weekly round-up, with this tool as the working
  model of the rules.

**Not reusable yet:** changed rules are saved in the browser only. Saving them per
company needs sign-in and a database, which I left out on purpose.
