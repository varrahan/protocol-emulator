# Run in Ubuntu / WSL. Dependencies and build products stay out of Git.
export PDK := ihp-sg13cmos5l
export PDK_ROOT := $(CURDIR)/pdk
export PATH := $(CURDIR)/.venv/bin:$(PATH)
export LIBRELANE_VERSION := 3.1.0rc1
TT := .venv/bin/python tt/tt_tool.py --pdk $(PDK)
EDA := bash scripts/eda.sh

.PHONY: check setup setup-asic config lint test test-tools test-fifo test-bridge harden check-layout precheck test-gl verify power power-audit hold-report test-packet-gates

check: config lint test-tools test-fifo test

setup:
	bash scripts/setup.sh

setup-asic:
	bash scripts/setup.sh --asic

config:
	$(TT) --check-docs --create-user-config

lint:
	$(MAKE) -C test lint

test-tools:
	python -m pytest -q test/test_tools.py test/test_hold_eco.py test/test_clock_trim.py test/test_sram_energy.py test/test_power_audit.py

test-fifo:
	mkdir -p test/output
	iverilog -g2012 -s fifo_tb -o test/output/fifo.vvp test/clock_gate.v src/protocol_channel.v test/fifo_tb.v
	vvp test/output/fifo.vvp

test:
	$(MAKE) -C test -B
	python -m cocotb_tools.check_results test/results.xml

test-bridge:
	mkdir -p test/output
	BRIDGE_SWEEP=1 $(MAKE) -C test -B COCOTB_TEST_MODULES=route_checks COCOTB_RESULTS_FILE=output/bridge.xml
	python -m cocotb_tools.check_results test/output/bridge.xml

harden: config
	python scripts/sram_lef.py --check
	$(EDA) $(TT) --harden --no-docker
	$(MAKE) check-layout
	$(TT) --print-warnings --print-stats --create-tt-submission

check-layout:
	python scripts/check_layout.py
	python scripts/check_clocks.py

hold-report:
	python scripts/hold_report.py

power:
	bash scripts/power.sh

power-audit:
	@test -n "$(CONTROL)" || { echo "Set CONTROL to the previous routed 256x64 run" >&2; exit 1; }
	python scripts/replay_power.py --control "$(CONTROL)" --split "$(or $(RUN),runs/wokwi)" --jobs "$(or $(JOBS),4)"

precheck:
	$(EDA) bash -c 'cd tt/precheck && source ../../.venv-precheck/bin/activate && \
		python precheck.py --tech $(PDK) --gds "$(CURDIR)"/tt_submission/*.gds'

test-packet-gates:
	$(EDA) yosys -Q -s test/packet_gates.ys

test-gl:
	cp tt_submission/$$($(TT) --print-top-module).v test/gate_level_netlist.v
	$(MAKE) -C test -B GATES=yes
	python -m cocotb_tools.check_results test/results.xml

# Sequential ordering also keeps the two simulators from sharing results.xml.
verify: check
	$(MAKE) test-packet-gates
	$(MAKE) harden
	$(MAKE) precheck
	$(MAKE) test-gl
