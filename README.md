# Stuck candidates

Turns the weekly applicant export from Discovered into a "stuck candidates" email draft for each hiring manager, plus a summary page for the office manager.

Setup and usage: coming in the next commits. See DEFINITION_OF_DONE.md for what this tool will do.

## Run

```
python3 stuck.py data/sample_export.csv
```

## Test

```
python3 -m unittest discover -s tests -v
```
