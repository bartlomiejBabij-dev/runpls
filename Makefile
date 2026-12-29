PYTHON ?= python3
BIN ?= $(HOME)/.local/bin

.PHONY: help test lint format build install uninstall clean

help: ## show this list
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 12

test: ## run the tests, which need nothing but Python
	$(PYTHON) -m unittest

lint: ## check style and types (needs ruff and mypy)
	ruff check .
	ruff format --check .
	mypy

format: ## tidy up the code (needs ruff)
	ruff check --fix .
	ruff format .

build: ## pack everything into dist/runpls.pyz
	$(PYTHON) scripts/build_pyz.py

install: build ## put this checkout's runpls into ~/.local/bin
	mkdir -p "$(BIN)"
	cp dist/runpls.pyz "$(BIN)/runpls"

uninstall: ## remove it again
	rm -f "$(BIN)/runpls"

clean: ## remove everything that was built
	rm -rf dist
