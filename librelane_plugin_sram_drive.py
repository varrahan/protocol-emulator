# SPDX-License-Identifier: Apache-2.0
"""Finalize IHP SRAM drivers, bus routing guides and local hold repair."""
from pathlib import Path

from librelane.config import Variable
from librelane.steps import Step
from librelane.steps.openroad import OpenROADStep


@Step.factory.register()
class SizeSramDrivers(OpenROADStep):
    id = "Project.SizeSramDrivers"
    name = "Size SRAM Drivers and Guide Bus Routing"

    config_vars = OpenROADStep.config_vars + [
        Variable(
            "SRAM_BUS_GUIDES",
            bool,
            "Guide long vertical SRAM bus segments onto Metal4 after timing repair.",
            default=False,
        ),
    ]

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "sram_drive.tcl")
