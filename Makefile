# make test | make sample | make serve
PYTHON ?= python3

.PHONY: test sample serve

test:
	$(PYTHON) -m unittest discover -s backend/tests -t backend

sample:
	$(PYTHON) stuck.py data/sample_export.csv --as-of 2026-11-30

serve:
	$(PYTHON) stuck.py --serve
