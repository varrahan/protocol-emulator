# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(CURDIR)/../src
PROJECT_SOURCES = project.v protocol_channel.v packet_engine.v serial_transfer.v pulse_capture.v sram_bb.v

# Same IHP functional model in RTL and netlist simulations.
VERILOG_SOURCES += $(CURDIR)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
VERILOG_SOURCES += $(CURDIR)/sram_model/RM_IHPSG13_1P_256x32_c2_bm_bist.v
COMPILE_ARGS += -DSIM -DFUNCTIONAL

ifneq ($(GATES),yes)

# RTL simulation with a monolithic reference for each split memory.
VERILOG_SOURCES += $(CURDIR)/sram_model/RM_IHPSG13_1P_256x64_c2_bm_bist.v
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(CURDIR)/clock_gate.v $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
STD_CELLS = $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v
ifeq ($(SIM),icarus)
VERILOG_SOURCES += $(SIM_BUILD)/functional_cells.v
else
VERILOG_SOURCES += $(STD_CELLS)
endif

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(CURDIR)/gate_level_netlist.v

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(CURDIR)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test,packet_checks,field_checks,route_checks
ifneq ($(GATES),yes)
COCOTB_TEST_MODULES := $(COCOTB_TEST_MODULES),power_checks
endif

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim

# Icarus ignores the timing checks that drive delayed_CLK and delayed_D.
# Use a local zero-delay view of the same IHP gates and UDPs for simulation.
ifeq ($(GATES),yes)
$(SIM_BUILD)/functional_cells.v: $(STD_CELLS) functional_cells.py | $(SIM_BUILD)
	python3 functional_cells.py $< $@
endif

.PHONY: lint
lint:
	verilator --lint-only -Wall -Wno-DECLFILENAME $(CURDIR)/clock_gate.v -I$(SRC_DIR) $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
