# SPDX-License-Identifier: Apache-2.0
"""Keep small IHP clock drivers downstream of the primary input."""
from pathlib import Path

from librelane.steps import Step
from librelane.steps.openroad import OpenROADStep


@Step.factory.register()
class SizeClockInput(OpenROADStep):
    id = "Project.SizeClockInput"
    name = "Size Primary Clock Buffer"

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "clock_input.tcl")
