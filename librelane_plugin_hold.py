# SPDX-License-Identifier: Apache-2.0
"""Post-route hold ECO. The stock extraction and signoff still run afterwards."""
from pathlib import Path

from librelane.state import DesignFormat
from librelane.steps import Step
from librelane.steps.openroad import DetailedRouting, OpenROADStep, RCX

from scripts.clock_trim import write_plan
from scripts.hold_eco import clock_route, write_patches
from scripts.hold_margin import select_margin
from scripts.select_holds import select
from scripts.sni_launch import check_launch


@Step.factory.register()
class HoldExtraction(RCX):
    id = "Project.HoldExtraction"
    name = "Extract First Route for Hold Selection"


@Step.factory.register()
class PruneHold(OpenROADStep):
    id = "Project.PruneHold"
    name = "Prune Local Hold Repairs"
    inputs = OpenROADStep.inputs + [DesignFormat.NETLIST, DesignFormat.DEF, DesignFormat.SPEF]

    def run(self, state_in, **kwargs):
        sram, = self.config["MACROS"].values()
        spef, = state_in[DesignFormat.SPEF].values()
        layout = Path(state_in[DesignFormat.DEF])
        write_patches(layout, Path(self.step_dir) / "clock_patches.txt")
        select(Path(self.step_dir), self.config["STA_CORNERS"], self.config["CELL_LIBS"],
               sram.lib, Path(state_in[DesignFormat.NETLIST]), Path(spef),
               layout)
        views, metrics = super().run(state_in, **kwargs)
        if clock_route(layout, fixed=False) != clock_route(views[DesignFormat.DEF]):
            raise ValueError("Clock geometry changed while fixing the primary route")
        return views, metrics

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "prune_hold.tcl")


@Step.factory.register()
class RoutePruned(DetailedRouting):
    id = "Project.RoutePruned"
    name = "Route Pruned Data Nets"
    inputs = DetailedRouting.inputs + [DesignFormat.DEF]

    def run(self, state_in, **kwargs):
        views, metrics = super().run(state_in, **kwargs)
        if clock_route(state_in[DesignFormat.DEF]) != clock_route(views[DesignFormat.DEF]):
            raise ValueError("Clock geometry changed while routing pruned nets")
        return views, metrics

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "route_pruned.tcl")


@Step.factory.register()
class TrimClocks(OpenROADStep):
    id = "Project.TrimClocks"
    name = "Trim Clock Balancing Chains and Size Selected Leaves"
    inputs = OpenROADStep.inputs + [DesignFormat.NETLIST, DesignFormat.DEF]

    def run(self, state_in, **kwargs):
        write_plan(state_in[DesignFormat.NETLIST], self.step_dir)
        views, metrics = super().run(state_in, **kwargs)
        check_launch(Path(state_in[DesignFormat.NETLIST]).read_text(),
                     Path(views[DesignFormat.NETLIST]).read_text())
        if clock_route(state_in[DesignFormat.DEF]) != clock_route(views[DesignFormat.DEF]):
            raise ValueError("Primary route changed while trimming clock drivers")
        return views, metrics

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "trim_clocks.tcl")


@Step.factory.register()
class RouteClocks(RoutePruned):
    id = "Project.RouteClocks"
    name = "Route Trimmed Clock Nets"


@Step.factory.register()
class MarginExtraction(RCX):
    id = "Project.MarginExtraction"
    name = "Extract Routed Clock and Data Paths"


@Step.factory.register()
class PadHold(OpenROADStep):
    id = "Project.PadHold"
    name = "Pad Short Data Paths After Clock Trim"
    inputs = OpenROADStep.inputs + [DesignFormat.NETLIST, DesignFormat.DEF, DesignFormat.SPEF]

    def run(self, state_in, **kwargs):
        sram, = self.config["MACROS"].values()
        spef, = state_in[DesignFormat.SPEF].values()
        layout = Path(state_in[DesignFormat.DEF])
        select_margin(Path(self.step_dir), self.config["STA_CORNERS"], self.config["CELL_LIBS"],
                      sram.lib, Path(state_in[DesignFormat.NETLIST]), Path(spef), layout)
        views, metrics = super().run(state_in, **kwargs)
        if clock_route(layout) != clock_route(views[DesignFormat.DEF]):
            raise ValueError("Primary route changed while padding data paths")
        return views, metrics

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "pad_hold.tcl")


@Step.factory.register()
class RouteMargin(RoutePruned):
    id = "Project.RouteMargin"
    name = "Route Post-trim Hold Repairs"
