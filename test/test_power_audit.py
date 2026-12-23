# SPDX-License-Identifier: Apache-2.0
"""Regression tests for the routed power window and IHP energy accounting."""
import pytest

from scripts.power_vcd import normalize
from scripts.sram_audit import bits, calc, cross_check, measure

HEADER = b"""$timescale
    1ps
$end
$var wire 8 A address [7:0] $end
$var wire 1 ! clk $end
$enddefinitions $end
"""
CYCLE = b"""
#200
$dumpvars
b1 A
0!
$end
#8533
1!
bx01 A
#16866
0!
bz A
#16867
$dumpoff
x!
bx A
$end
#25000
"""


def test_settled_window():
    result = normalize(HEADER + CYCLE, 1)
    assert b'b00000001 A' in result
    assert b'bxxxxxx01 A' in result
    assert result.endswith(b'#16866\n0!\nbzzzzzzzz A\n')
    assert b'$dumpoff' not in result
    assert bits('x01', 8) == '10xxxxxx'
    assert bits('01', 8) == '10000000'


def test_truncated_or_inconsistent_trace():
    for bad in (CYCLE.replace(b'#16867', b'#16868'), CYCLE.replace(b'#200', b'#201'),
                CYCLE.replace(b'$dumpoff', b'$end'), CYCLE.replace(b'b1 A', b'b111111111 A')):
        with pytest.raises(ValueError):
            normalize(HEADER + bad, 1)


def test_two_macro_traces(tmp_path):
    # MEN and REN fall on the read edge. The old address must be used.
    header = HEADER.split(b'$var')[0] + b'$scope module power_tb $end\n$scope module dut $end\n'
    pins = ('A_MEN', 'A_WEN', 'A_REN', 'A_CLK', 'A_ADDR', 'A_BM', 'A_DIN', 'A_DOUT')
    for i in range(2):
        header += f'$scope module lane{i}.sram $end\n'.encode()
        for key, pin in zip('ABCDEFGH', pins, strict=True):
            header += f'$var wire {8 if pin == "A_ADDR" else 1} {key} {pin} $end\n'.encode()
        header += b'$upscope $end\n'
    vcd = tmp_path/'spi.vcd'
    vcd.write_bytes(header + b"""$upscope $end
$upscope $end
$enddefinitions $end
#0
1A
0B
1C
0D
b01 E
0F
0G
xH
#8333
0A
0C
1D
b11 E
1H
#16666
0D
""")
    ps, banks, addresses = measure(vcd)
    assert ps == 16666
    assert len(addresses) == 2
    assert banks['lane0.sram']['dwell'] == {'101': 8333, '000': 8333}
    assert banks['lane1.sram']['x_outputs'] == {'0': 1}
    wd = vcd.with_suffix('')
    wd.mkdir()
    log = wd/'edges.log'
    log.write_text('EDGE 8333 lane0.sram 101 01\nEDGE 8333 lane1.sram 101 01\n')
    cross_check(vcd)
    log.write_text(log.read_text().replace('101 01', '101 03'))
    with pytest.raises(ValueError, match='access mismatch'):
        cross_check(vcd)


def test_marginal_joint_and_sampled_energy_are_distinct():
    bank = dict(dwell={'101': 500, '000': 500}, edges={'101': 1},
                changes={'A_ADDR:01:10': 1}, outputs={'0': 1}, x_outputs={'1': 1})
    counts = {'ps': 1000, 'banks': {'a': bank}}
    # One pJ over 1000 ps is one mW. In this example the two enables
    # are each high half the time, always together on the active edge.
    library = {'A_CLK': {'101': 40, '000': 0}, 'A_ADDR': {'0': (2, 1), '1': (6, 1)}}
    caps = {('a', '0'): (0.01, 0.02), ('a', '1'): (0.02, 0.04)}
    totals = calc(counts, (library, 1.0, 0.0001), caps)
    assert [totals[k] for k in ('independent', 'joint', 'clock')] == [10, 20, 40]
    assert [totals[k] for k in ('in_low', 'inputs', 'in_high')] == [2, 4, 6]
    assert [totals[k] for k in ('out_low', 'outputs', 'out_high')] == pytest.approx([.005, .02, .03])
    assert totals['leakage'] == .0001
