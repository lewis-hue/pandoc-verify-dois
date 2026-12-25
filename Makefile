.PHONY: test check-sample pandoc-sample

test:
	pytest -v

check-sample:
	python scripts/verify_pandoc_dois.py examples/sample-paper.md examples/references.bib

pandoc-sample:
	pandoc examples/sample-paper.md --lua-filter=verify-dois.lua --citeproc -o /tmp/sample-paper.html
