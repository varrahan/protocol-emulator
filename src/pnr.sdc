# Apply the normal timing model, then ask the resizer to improve slew
# earlier than the standard-cell library alone would require. The SRAM
# inputs have much tighter transition limits than the standard cells.
source $::env(SCRIPTS_DIR)/base.sdc
set_max_transition 0.55 [current_design]
