PYTHON ?= python
.PHONY: setup data reproduce verify smoke test analysis
setup:
	$(PYTHON) -m pip install -r requirements.txt
data:
	$(PYTHON) run.py data
reproduce:
	$(PYTHON) run.py reproduce
verify:
	$(PYTHON) run.py verify
smoke:
	$(PYTHON) run.py smoke
analysis:
	$(PYTHON) run.py analysis --full
test:
	$(PYTHON) run.py test
