# SPDX-License-Identifier: Apache-2.0
"""Post-route hold ECO. The stock extraction and signoff still run afterwards."""
from pathlib import Path

from librelane.common import Path as DesignPath
from librelane.state import DesignFormat
from librelane.steps import Step
from librelane.steps.openroad import DetailedRouting, FillInsertion, OpenROADStep, RCX, RepairAntennasPostDRT

from scripts.balance_hold import write_balance
from scripts.check_clocks import at_corner, fifo_paths, fifo_pin_list
from scripts.clock_groups import write_regroup
from scripts.active_clock import verify_compact, verify_connectivity, write_compact
from scripts.clock_trim import read_tree, verify, verify_signal_sizes, write_plan
from scripts.fast_hold import freeze_clocks, write_fast
from scripts.hold_eco import clock_route, write_patches
from scripts.hold_recovery import write_locks, write_recovery
from scripts.margin_hold import RESERVE, screen
from scripts.select_holds import select
from scripts.tie_groups import freed_sites, write_groups


@Step.factory.register()
class SeedRoute(DetailedRouting):
    """Resume the initial route at the pre-antenna database used for Revision 6."""
    id = "Project.SeedRoute"
    name = "Seed Detailed Routing"

    def __init__(self, *args, **kwargs):
        # LibreLane 3.1 separates detailed routing from antenna repair.
        kwargs["DRT_OPT_ITERS"] = 12
        super().__init__(*args, **kwargs)

    def run(self, state_in, **kwargs):
        _, metrics = super().run(state_in, **kwargs)
        # Keep the incoming netlist and constraints until routing resumes.
        odb = Path(self.step_dir) / "drt-run-0" / (self.config["DESIGN_NAME"] + ".odb")
        if not odb.is_file() or not odb.stat().st_size:
            raise ValueError("Missing first-pass detailed routing database")
        return {DesignFormat.ODB: DesignPath(str(odb))}, metrics


@Step.factory.register()
class RepairRoute(DetailedRouting):
    """Repair antennas before extracting or protecting any more clocks."""
    id = "Project.DetailedRouting"
    name = "Resume Detailed Routing and Repair Antennas"
    config_vars = DetailedRouting.config_vars + [
        var for var in RepairAntennasPostDRT.get_all_config_variables()
        if var.name.startswith("DRT_ANTENNA_REPAIR_")
    ]

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "route_repair.tcl")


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
        write_groups(layout, Path(self.step_dir) / "tie_groups.txt")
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
class RoutePruned(RepairRoute):
    id = "Project.RoutePruned"
    name = "Route Pruned Data Nets"
    inputs = DetailedRouting.inputs + [DesignFormat.DEF]

    def __init__(self, *args, **kwargs):
        # The four-iteration resume budget must not limit either final repair.
        kwargs["DRT_OPT_ITERS"] = {"Project.RoutePruned": 5, "Project.RouteClocks": 10}.get(self.id, 64)
        super().__init__(*args, **kwargs)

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
    prepare_plan = staticmethod(write_plan)

    def run(self, state_in, **kwargs):
        self.prepare_plan(state_in[DesignFormat.NETLIST], self.step_dir)
        views, metrics = super().run(state_in, **kwargs)
        if self.id == "Project.TrimClocks":
            verify(read_tree(Path(state_in[DesignFormat.NETLIST]).read_text()),
                   read_tree(Path(views[DesignFormat.NETLIST]).read_text()))
            verify_signal_sizes(Path(state_in[DesignFormat.NETLIST]).read_text(),
                                Path(views[DesignFormat.NETLIST]).read_text())
        if self.id == "Project.CompactCore":
            original = Path(state_in[DesignFormat.NETLIST]).read_text()
            edited = Path(views[DesignFormat.NETLIST]).read_text()
            verify_compact(read_tree(original), read_tree(edited))
            verify_connectivity(original, edited)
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
class CompactCore(TrimClocks):
    id = "Project.CompactCore"
    name = "Shorten Active Clock Paths"
    prepare_plan = staticmethod(write_compact)

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "active_clock.tcl")


@Step.factory.register()
class RouteCore(RoutePruned):
    id = "Project.RouteCore"
    name = "Route Active Clock Paths"


@Step.factory.register()
class RegroupClocks(TrimClocks):
    id = "Project.RegroupClocks"
    name = "Regroup Local Clock Loads on the Compact Tile"
    prepare_plan = staticmethod(write_regroup)


@Step.factory.register()
class RouteGroups(RoutePruned):
    id = "Project.RouteGroups"
    name = "Route Regrouped Clock Nets"


@Step.factory.register()
class RecoverHold(TrimClocks):
    id = "Project.RecoverHold"
    name = "Repair Enable and FIFO Data Paths"
    prepare_plan = staticmethod(write_recovery)
    prepare_locks = staticmethod(write_locks)

    def run(self, state_in, **kwargs):
        self.prepare_locks(state_in[DesignFormat.DEF], self.step_dir)
        return super().run(state_in, **kwargs)

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "recover_hold.tcl")


@Step.factory.register()
class RouteRecovery(RoutePruned):
    id = "Project.RouteRecovery"
    name = "Route Enable and FIFO Repairs"


@Step.factory.register()
class FastHold(RecoverHold):
    id = "Project.FastHold"
    name = "Add Local Fast-Corner Data Delays"
    prepare_plan = staticmethod(write_fast)
    prepare_locks = staticmethod(freeze_clocks)


@Step.factory.register()
class RouteFastHold(RoutePruned):
    id = "Project.RouteFastHold"
    name = "Route Local Fast-Corner Repairs"


@Step.factory.register()
class MarginExtraction(RCX):
    id = "Project.MarginExtraction"
    name = "Extract Repaired Layout for Fast Hold Screening"


@Step.factory.register()
class MarginHold(OpenROADStep):
    id = "Project.MarginHold"
    name = "Buffer Short Data and Clock Enable Paths"
    inputs = PruneHold.inputs

    def run(self, state_in, **kwargs):
        views = {}
        sram, = self.config["MACROS"].values()
        for corner in RESERVE:
            view, = [c for c in self.config["STA_CORNERS"] if f"_{corner}_" in c]
            views[corner] = at_corner(self.config["CELL_LIBS"], view), at_corner(sram.lib, view)
        spef, = state_in[DesignFormat.SPEF].values()
        lef, = self.config["CELL_LEFS"]
        nl = Path(state_in[DesignFormat.NETLIST])
        screen(Path(self.step_dir), nl, Path(state_in[DesignFormat.DEF]), Path(lef),
               spef, views, fifo_pin_list(fifo_paths(read_tree(nl.read_text()))))
        return super().run(state_in, **kwargs)

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "recover_hold.tcl")


@Step.factory.register()
class RouteMarginHold(RoutePruned):
    id = "Project.RouteMarginHold"
    name = "Route Private Margin Repairs"


@Step.factory.register()
class BalanceHold(TrimClocks):
    id = "Project.BalanceHold"
    name = "Balance SRAM Clocks and Restore Setup and FIFO Margins"
    prepare_plan = staticmethod(write_balance)

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "recover_hold.tcl")


@Step.factory.register()
class RouteBalanceHold(RoutePruned):
    id = "Project.RouteBalanceHold"
    name = "Route Balance Changes"


@Step.factory.register()
class LocalFill(FillInsertion):
    id = "Project.LocalFill"
    name = "Limit Decap Leakage on Reclaimed Reset Sites"

    def run(self, state_in, **kwargs):
        directory = Path(self.step_dir)
        first, = directory.parent.glob("*-*-detailedrouting/*.def")
        with (directory / "freed.txt").open("w") as out:
            for x, y, orient in freed_sites(first, Path(state_in[DesignFormat.DEF])):
                print(x, y, "R0" if orient == "N" else "MX", file=out)
        return super().run(state_in, **kwargs)

    def get_script_path(self):
        return str(Path(__file__).resolve().parent / "scripts" / "local_fill.tcl")
