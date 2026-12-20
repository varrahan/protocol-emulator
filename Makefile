# Run in Ubuntu / WSL. Dependencies and build products stay out of Git.
export PDK := ihp-sg13cmos5l
export PDK_ROOT := $(CURDIR)/pdk
export PATH := $(CURDIR)/.venv/bin:$(PATH)
export LIBRELANE_VERSION := 3.1.0rc1
TT := .venv/bin/python tt/tt_tool.py --pdk $(PDK)
EDA := bash scripts/eda.sh

.PHONY: check setup setup-asic config lint test test-tools harden check-layout precheck test-gl verify power

check: config lint test-tools test

setup:
	bash scripts/setup.sh

setup-asic:
	bash scripts/setup.sh --asic

config:
	$(TT) --check-docs --create-user-config

lint:
	$(MAKE) -C test lint

test-tools:
	python -m pytest -q test/test_tools.py

test:
	$(MAKE) -C test -B
	python -m cocotb_tools.check_results test/results.xml

harden: config
	python scripts/sram_lef.py --check
	$(EDA) $(TT) --harden --no-docker
	$(MAKE) check-layout
	$(TT) --print-warnings --print-stats --create-tt-submission

check-layout:
	python scripts/check_layout.py
	python scripts/check_clocks.py

power:
	bash scripts/power.sh

precheck:
	$(EDA) bash -c 'cd tt/precheck && source ../../.venv-precheck/bin/activate && \
		python precheck.py --tech $(PDK) --gds "$(CURDIR)"/tt_submission/*.gds'

test-gl:
	cp tt_submission/$$($(TT) --print-top-module).v test/gate_level_netlist.v
	$(MAKE) -C test -B GATES=yes
	python -m cocotb_tools.check_results test/results.xml

# Sequential ordering also keeps the two simulators from sharing results.xml.
verify: check
	$(MAKE) harden
	$(MAKE) precheck
	$(MAKE) test-gl
