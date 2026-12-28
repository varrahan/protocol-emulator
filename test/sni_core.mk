# SPDX-License-Identifier: Apache-2.0
# Short paired Ethernet sweep, duty in percent and peak edge jitter in ps.
# make -C test -f sni_core.mk SNI_CORE_MODELS="rtl slow typ fast"
SNI_CORE_POINTS ?= 50/0 45/125 55/125 49/50 51/50
SNI_CORE_MODELS ?= rtl
SNI_PAD_SKEW_PS ?= 2000
SNI_PAD_MODE ?= independent
SNI_SDF_DIR ?= $(CURDIR)/output/sni-grid/sdf
SNI_BUILD_ROOT ?= sim_build

ifndef SNI_CORE_MODEL
.PHONY: sweep
sweep:
ifneq ($(PROGRAMS_READY),1)
	$(MAKE) -C .. check-golden
endif
	@set -eu; for model in $(SNI_CORE_MODELS); do \
		for point in $(SNI_CORE_POINTS); do \
			$(MAKE) --no-print-directory -f sni_core.mk sim PROGRAMS_READY=1 \
				SNI_CORE_MODEL=$$model SNI_CORE_DUTY_PCT=$${point%/*} \
				SNI_CORE_JITTER_PS=$${point#*/} SNI_PAD_SKEW_PS=$(SNI_PAD_SKEW_PS); \
		done; \
	done
else
ifeq ($(filter $(SNI_CORE_MODEL),rtl slow typ fast),)
$(error SNI_CORE_MODEL must be rtl, slow, typ or fast)
endif
export SNI_CORE_DUTY_PCT SNI_CORE_JITTER_PS
override SIM_BUILD := $(SNI_BUILD_ROOT)/core-$(SNI_CORE_MODEL)
COCOTB_RESULTS_FILE := $(SIM_BUILD)/$(SNI_PAD_MODE)-$(SNI_PAD_SKEW_PS)-$(SNI_CORE_DUTY_PCT)-$(SNI_CORE_JITTER_PS).xml
ifneq ($(SNI_CORE_MODEL),rtl)
# These two files contain the SDF-derived delays for this routed corner.
GATES := yes
PDK_ROOT ?= $(abspath ../pdk)
PDK ?= ihp-sg13cmos5l
model_dir := $(SNI_SDF_DIR)/$(SNI_CORE_MODEL)
override VERILOG_SOURCES := $(CURDIR)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
	$(CURDIR)/sram_model/RM_IHPSG13_1P_256x32_c2_bm_bist.v \
	$(PDK_ROOT)/$(PDK)/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v \
	$(model_dir)/cells.v $(model_dir)/timed.v $(CURDIR)/sni_skew_tb.v
COMPILE_ARGS += -gspecify -DSYNTHESIS
endif
include sni_skew.mk
endif
