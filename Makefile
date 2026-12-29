# Run in Ubuntu / WSL. Dependencies and build products stay out of Git.
export PDK := ihp-sg13cmos5l
export PDK_ROOT := $(CURDIR)/pdk
export PATH := $(CURDIR)/.venv/bin:$(PATH)
export LIBRELANE_VERSION := 3.1.0rc1
.DEFAULT_GOAL := programs
TT := .venv/bin/python tt/tt_tool.py --pdk $(PDK)
EDA := bash scripts/eda.sh
PEC := target/release/pec
COCOTB_RESULTS_FILE ?= results.xml

# Wait for any cleanup already in progress. Once make has started, the
# cleaner sees this process even between recipes.
ifneq ($(shell flock -s . true && echo ready),ready)
$(error Could not lock the project directory)
endif
ifneq ($(filter clean,$(MAKECMDGOALS)),)
ifneq ($(MAKECMDGOALS),clean)
$(error Run make clean separately from build targets)
endif
endif

.PHONY: clean
clean:
	@exec python3 -B scripts/clean.py $(if $(filter-out 0,$(DRY_RUN)),--dry-run)

.PHONY: check setup setup-asic config lint test test-tools test-fifo test-bridge harden check-layout precheck test-gl verify power power-audit hold-report test-packet-gates

check: config lint test-rust test-tools test-fifo test

setup:
	bash scripts/setup.sh

setup-asic:
	bash scripts/setup.sh --asic

config:
	$(TT) --check-docs --create-user-config

lint:
	$(MAKE) -C test lint

.PHONY: test-pec
test-pec: check-golden
	python -m pytest -q test/test_assembly.py test/test_compiler.py

test-tools: test-pec
	python -m pytest -q test/test_sensor.py test/test_lab.py test/test_setup_paths.py
	python -m pytest -q test/test_tools.py test/test_optimizer.py test/test_simulator.py test/test_stdlib.py \
		test/test_hold_eco.py test/test_clock_trim.py test/test_sram_energy.py test/test_power_audit.py test/test_power_grid.py \
		test/test_sni_core_clock.py test/test_clean.py

.PHONY: toolchain programs check-golden rtl-programs rust test-rust benchmark-rust benchmark-compiler
toolchain test-rust benchmark-rust benchmark-compiler: export PATH := $(PATH):$(CURDIR)/.tools/rust-local/usr/bin
toolchain:
	cargo build --locked --release --bin pec

rust: programs

programs: toolchain
	mkdir -p target/release/stdlib
	@set -e; for src in examples/stdlib/*.pe; do \
		out=target/release/stdlib/$$(basename "$$src" .pe); \
		$(PEC) compile "$$src" -o "$$out.asm"; \
		$(PEC) assemble "$$out.asm" -o "$$out.bin"; \
	done

# Read-only comparison. Builds must never regenerate the reference images.
check-golden: programs
	cd test/golden && sha256sum --check --quiet SHA256SUMS
	cd target/release/stdlib && sha256sum --check ../../../test/golden/SHA256SUMS

# Build the handwritten protocols before launching cocotb. The bench also
# invokes pec for assembly fixtures with randomized or test-specific operands.
rtl-programs: check-golden
	mkdir -p target/release/rtl
	@set -e; for src in examples/*.pe test/programs/*.pe; do \
		out=target/release/rtl/$$(basename "$$src" .pe); \
		$(PEC) compile "$$src" --report -o "$$out.bin" 2>"$$out.report" || { cat "$$out.report" >&2; exit 1; }; \
	done
	$(PEC) assemble examples/bridge_spi_tx.asm -o target/release/rtl/bridge_spi_tx.bin
	$(PEC) assemble examples/status_wire.asm -o target/release/rtl/status_wire.bin
	$(PEC) compile examples/buffer_check.pe --no-opt -o target/release/rtl/buffer_check.no-opt.bin

test-rust: test-pec
	cargo test --locked --workspace

benchmark-rust benchmark-compiler: check-golden
	cargo build --locked --release --example bench_assembler
	python -m tools.benchmark_assembler $(if $(filter benchmark-compiler,$@),--compiler)

test-fifo:
	mkdir -p test/output
	iverilog -g2012 -s fifo_tb -o test/output/fifo.vvp test/clock_gate.v src/protocol_channel.v test/fifo_tb.v
	vvp test/output/fifo.vvp

test: rtl-programs
	$(MAKE) -C test -B PROGRAMS_READY=1
	cd test && python -m cocotb_tools.check_results "$(COCOTB_RESULTS_FILE)"

.PHONY: lab-capture lab
lab-capture: rtl-programs
	mkdir -p test/output
	$(MAKE) -C test -B PROGRAMS_READY=1 SIM_BUILD=sim_build/lab COCOTB_TEST_MODULES=lab_checks COCOTB_RESULTS_FILE=output/lab.xml
	python -m cocotb_tools.check_results test/output/lab.xml
	python -m tools.lab build

lab: toolchain
	python -m tools.lab serve

test-bridge: rtl-programs
	mkdir -p test/output
	BRIDGE_SWEEP=1 $(MAKE) -C test -B PROGRAMS_READY=1 SIM_BUILD=sim_build/bridge COCOTB_TEST_MODULES=route_checks COCOTB_RESULTS_FILE=output/bridge.xml
	python -m cocotb_tools.check_results test/output/bridge.xml

.PHONY: test-route-plan
test-route-plan: config
	$(EDA) bash -c 'export PYTHONPATH="$$PWD"; python test/route_plan.py'

harden: test-route-plan
	python scripts/sram_lef.py --check
	$(EDA) $(TT) --harden --no-docker
	$(MAKE) check-layout
	$(TT) --print-warnings --print-stats --create-tt-submission

check-layout:
	# Report both sets of margins even if one fails. Either failure blocks packaging.
	@status=0; \
	python scripts/check_layout.py || status=$$?; \
	python scripts/check_clocks.py || status=$$?; \
	exit $$status

.PHONY: setup-report
setup-report:
	python scripts/setup_paths.py

hold-report:
	python scripts/hold_report.py

power: programs
	bash scripts/power.sh

power-audit: programs
	@test -n "$(CONTROL)" || { echo "Set CONTROL to the previous routed 256x64 run" >&2; exit 1; }
	python scripts/replay_power.py --control "$(CONTROL)" --split "$(or $(RUN),runs/wokwi)" --jobs "$(or $(JOBS),4)"

precheck:
	$(EDA) bash -c 'cd tt/precheck && source ../../.venv-precheck/bin/activate && \
		python precheck.py --tech $(PDK) --gds "$(CURDIR)"/tt_submission/*.gds'

test-packet-gates:
	$(EDA) yosys -Q -s test/packet_gates.ys

.PHONY: test-sleep test-formal test-archive
test-sleep: rtl-programs
	mkdir -p test/output
	$(MAKE) -C test -B sim CHECK_SLEEP=1 PROGRAMS_READY=1 SIM_BUILD=sim_build/sleep COCOTB_RESULTS_FILE=output/sleep.xml
	python -m cocotb_tools.check_results test/output/sleep.xml

test-formal: rtl-programs
	python scripts/prove.py

ARCHIVE ?= test/output/revision6-active-evidence.zip
test-archive: rtl-programs
	python scripts/check_gate_archive.py "$(ARCHIVE)"

test-gl: rtl-programs
	cp tt_submission/$$($(TT) --print-top-module).v test/gate_level_netlist.v
	$(MAKE) -C test -B GATES=yes PROGRAMS_READY=1
	cd test && python -m cocotb_tools.check_results "$(COCOTB_RESULTS_FILE)"

# Sequential ordering also keeps the two simulators from sharing results.xml.
verify: check
	$(MAKE) test-packet-gates
	$(MAKE) harden
	$(MAKE) precheck
	$(MAKE) test-gl
