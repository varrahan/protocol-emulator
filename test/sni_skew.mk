# SPDX-License-Identifier: Apache-2.0
# Run just the paired SNI clock regression through a physical pad model.
# make -C test -f sni_skew.mk SNI_PAD_SKEW_PS=2880 SNI_PAD_MODE=independent
SNI_PAD_SKEW_PS ?= 2880
SNI_PAD_MODE ?= independent
ifeq ($(filter $(SNI_PAD_MODE),independent balanced reverse),)
$(error SNI_PAD_MODE must be independent, balanced or reverse)
endif

# The Verilog wrapper supplies the full pad delay. Disable the uniform
# delay inside the Python driver so it samples at the external PHY.
override export SNI_PAD_ROUND_TRIP_PS := 0
override TOPLEVEL := sni_skew_tb
override COCOTB_TEST_MODULES := packet_checks
override COCOTB_TEST_FILTER := jittered_phy_response
COCOTB_PLUSARGS += +skew_ps=$(SNI_PAD_SKEW_PS) +pad_mode=$(SNI_PAD_MODE)
ifeq ($(origin SIM_BUILD),undefined)
override SIM_BUILD := sim_build/skew-$(if $(filter yes,$(GATES)),gl,rtl)
endif
VERILOG_SOURCES += $(CURDIR)/sni_skew_tb.v

include Makefile
