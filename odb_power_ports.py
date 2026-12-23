# SPDX-License-Identifier: Apache-2.0
"""Expose full-width supply straps to the parent tile.

OpenROAD also marks its narrow channel repair rails as access points.
Keep that metal and every via in the special nets, but leave these rails
internal. Only eligible Metal4 stripes are tile power pins.
"""
import click
import odb
from reader import click_odb


def bounds(box):
    return box.xMin(), box.yMin(), box.xMax(), box.yMax()


@click.command()
@click_odb
def export_ports(reader):
    block = reader.block
    dbu = block.getDefUnits()
    minimum = round(2.10 * dbu)
    core = block.getCoreArea()
    for name in ("VPWR", "VGND"):
        term = block.findBTerm(name)
        net = block.findNet(name)
        if term is None or net is None or term.getNet().getId() != net.getId():
            raise click.ClickException(f"Missing supply terminal {name}")
        stripes = {bounds(box) for wire in net.getSWires() for box in wire.getWires()
                   if box.getTechLayer() and box.getTechLayer().getName() == "Metal4"}
        exported = 0
        for pin in term.getBPins():
            internal = []
            for box in pin.getBoxes():
                x0, y0, x1, y1 = bounds(box)
                if box.getTechLayer().getName() != "Metal4" or bounds(box) not in stripes:
                    raise click.ClickException(f"Unbacked {name} supply pin {bounds(box)}")
                if y0 > core.yMin() or y1 < core.yMax():
                    raise click.ClickException(f"Short {name} supply stripe {bounds(box)}")
                if x1 - x0 >= minimum:
                    exported += 1
                    continue
                if x1 - x0 != round(0.52 * dbu):
                    raise click.ClickException(f"Unexpected {name} rail width {x1 - x0}")
                internal.append(box)
            if len(internal) == len(pin.getBoxes()):
                raise click.ClickException(f"No eligible stripe left for {name}")
            for box in internal:
                print(f"Keeping {name} channel repair at {bounds(box)} internal")
                odb.dbBox_destroy(box)
        if not exported:
            raise click.ClickException(f"Missing external supply access for {name}")
        print(f"{name} exports {exported} Metal4 straps")


if __name__ == "__main__":
    export_ports()
