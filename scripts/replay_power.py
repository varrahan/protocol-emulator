# SPDX-License-Identifier: Apache-2.0
"""Reproduce the paired power audit from two routed designs under WSL."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys

from check_clocks import at_corner
from power_report import summarize
from power_vcd import prepare
from sram_audit import compare, cross_check


def setup_probes(folder, netlist, macro):
    """Observe the actual clocks at each instance in the functional netlist."""
    std = Path(os.environ['PDK_ROOT']) / os.environ['PDK'] / 'libs.ref/sg13cmos5l_stdcell/verilog'
    probes = ['    reg measuring = 0;']
    for name in sorted(macro['instances']):
        inst = 'dut.\\' + name + ' .A_'
        pins = ', '.join(inst + pin for pin in ('MEN', 'WEN', 'REN', 'ADDR'))
        probes.append(f'    always @(posedge {inst}CLK) if (measuring)\n'
                      f'        $display("EDGE %t {name} %b%b%b %h", $time, {pins});')
    tb = Path('test/power_tb.v').read_text()
    for marker, replacement in (
        ('    initial begin', '\n'.join(probes) + '\n    initial begin'),
        ('$dumpvars(0,dut);', '$dumpvars(0,dut);\n        measuring = 1;'),
        ('$dumpoff;', 'measuring = 0;\n        $dumpoff;')
    ):
        if tb.count(marker) != 1:
            raise ValueError(f'Check probe placement in power_tb.v at {marker}')
        tb = tb.replace(marker, replacement)
    (folder/'tb.v').write_text(tb)
    subprocess.run([sys.executable, 'test/functional_cells.py', std/'sg13cmos5l_stdcell.v',
                    folder/'functional.v'], check=True)
    subprocess.run(['iverilog', '-g2012', '-DSIM', '-DFUNCTIONAL', '-s', 'power_tb',
                    '-o', folder/'measure.vvp', *Path('test/sram_model').glob('*.v'),
                    std/'sg13cmos5l_udp.v', folder/'functional.v', netlist, folder/'tb.v'], check=True)


def simulate(folder, case):
    task, program, count, cycles = case
    wd = folder/task
    wd.mkdir(exist_ok=True)
    rows = subprocess.check_output([sys.executable, 'test/power_program.py', program, wd/'image.hex'],
                                   text=True).strip()
    args = ['vvp', folder/'measure.vvp', '+rows='+rows, '+count='+count, '+cycles='+cycles, '+'+task]
    if task in ('spi', 'single', 'spi0'):
        args.append('+loopback')
    with (wd/'edges.log').open('w') as log:
        subprocess.run(args, cwd=wd, stdout=log, stderr=subprocess.STDOUT, check=True)
    vcd = folder/(task+'.vcd')
    (wd/'activity.vcd').replace(vcd)
    prepare(vcd, int(cycles))
    cross_check(vcd)


def propagation_view(source):
    """Power only. Traverse A_DOUT so annotated activity reaches the read path."""
    text = source.read_text()
    if (text.count(': rising_edge ;') != 1 or
            'related_pin   : "A_CLK";' not in text.split(': rising_edge ;')[0][-100:]):
        raise ValueError(f'Unexpected memory clock arc in {source}')
    return text.replace(': rising_edge ;', ': combinational ;')


def write_tcl(folder):
    source = Path('scripts/power.tcl').read_text().split('set banks ')[0]
    header, rest = source.split('read_vcd ')
    (folder/'stock.tcl').write_text(source + 'exit\n')
    (folder/'caps.tcl').write_text(header + """report_worst_slack -max
foreach pin [get_pins *sram*/A_DOUT*] {
    puts "OUT [get_full_name $pin]"
    report_net -digits 10 [get_full_name [get_nets -of_objects $pin]]
}
exit
""")
    (folder/'prop.tcl').write_text(
        header + 'sta::set_debug read_vcd 1\nread_vcd ' +
        rest.replace('report_power -digits', 'sta::set_debug power 2\nreport_power -digits') + 'exit\n')


def replay(run, folder, jobs):
    folder.mkdir(exist_ok=True, parents=True)
    (folder/'prop').mkdir(exist_ok=True)
    config = json.loads((run/'resolved.json').read_text())
    macro, = config['MACROS'].values()
    netlist, = run.glob('final/nl/*.nl.v')
    spef, = run.glob('final/spef/nom/*.spef')
    sta, = run.glob('*-openroad-stapostpnr')
    cases = [line.split() for line in Path('test/power_cases.txt').read_text().splitlines()]
    corners = ('typ_1p20V_25C', 'slow_1p08V_125C', 'fast_1p32V_m40C')
    if set(config['STA_CORNERS']) != {'nom_'+c for c in corners}:
        raise ValueError(f'Check PVT corners in {run}')
    setup_probes(folder, netlist, macro)
    write_tcl(folder)
    for cn in config['STA_CORNERS']:
        lib = Path(at_corner(macro['lib'], cn))
        (folder/'prop'/lib.name).write_text(propagation_view(lib))

    def estimate(item):
        mode, task, corner = item
        cn = 'nom_'+corner
        lib = Path(at_corner(macro['lib'], cn))
        dest = folder/f'{task}-{corner}.rpt'
        if mode == 'caps':
            dest = folder/f'caps-{corner}.log'
        if mode == 'prop':
            dest = folder/'prop'/dest.name
            lib = folder/'prop'/lib.name
        env = dict(os.environ, NETLIST=str(netlist), PARASITICS=str(spef),
                   CONSTRAINTS=str(sta/cn/'resolved.sdc'), ACTIVITY=str(folder/(task+'.vcd')),
                   CELLS=at_corner(config['CELL_LIBS'], cn), MEMORY=str(lib))
        with dest.open('w') as log:
            subprocess.run(['bash', 'scripts/eda.sh', 'sta', '-no_init', '-exit', folder/(mode+'.tcl')],
                           env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(lambda case: simulate(folder, case), cases))
        items = [('caps', '', c) for c in corners]
        items.extend((mode, case[0], c) for case in cases for c in corners for mode in ('stock', 'prop'))
        list(pool.map(estimate, items))
    summarize(folder, corners)
    subprocess.run([sys.executable, 'scripts/sram_energy.py', '--run', run, '--reports', folder,
                    '--jobs', str(jobs)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control', type=Path, required=True)
    parser.add_argument('--split', type=Path, default=Path('runs/wokwi'))
    parser.add_argument('--folder', type=Path, default=Path('test/output/sram-audit/full'))
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    os.environ['PYTHONPATH'] = str(Path.cwd())
    folder = args.folder.resolve()
    if not folder.is_relative_to(Path.cwd()):
        parser.error('Use an output directory inside the project for scripts/eda.sh')
    replay(args.control, folder/'control', args.jobs)
    replay(args.split, folder/'power', args.jobs)
    compare(folder, args.control, args.split, args.jobs)


if __name__ == '__main__':
    main()
