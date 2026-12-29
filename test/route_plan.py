# SPDX-License-Identifier: Apache-2.0
"""Check the actual LibreLane step sequence before spending hours routing."""
import os

from librelane.config import Config
from librelane.flows import Flow
from librelane.state import State
from librelane.steps.openroad import DetailedRouting

# Each tuple gives the optimization and antenna-repair iteration ceilings.
EXPECTED = [
    ("Project.SeedRoute", 12, 0),
    ("Project.DetailedRouting", 4, 3),
    ("Project.RoutePruned", 5, 3),
    ("Project.RouteClocks", 10, 3),
    ("Project.RouteCore", 64, 3),
    ("Project.RouteMarginHold", 64, 3),
]


def check_plan(path):
    meta = Config.get_meta(path)
    flow_class = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
    flow = flow_class(path, pdk_root=os.environ["PDK_ROOT"], pdk=os.environ["PDK"])
    plan = []
    for step in flow.Steps:
        if issubclass(step, DetailedRouting):
            cfg = step(flow.config, State()).config
            if cfg["DRT_SEED"] != 42:
                raise ValueError(f"Unexpected routing seed for {step.id}")
            plan.append((step.id, cfg["DRT_OPT_ITERS"], cfg.get("DRT_ANTENNA_REPAIR_ITERS", 0)))
    if plan != EXPECTED:
        raise ValueError(f"Revision 6 routing plan changed. Expected {EXPECTED}, got {plan}")
    print("Verified six routing passes with antenna repair on the resume and all ECOs.")


if __name__ == "__main__":
    check_plan("src/config_merged.json")
