# SPDX-License-Identifier: Apache-2.0
"""Check the SRAM clock-energy cross-check independently of the PDK."""
import itertools
import pytest

from scripts.sram_energy import operations, zero_clock


def test_sample_before_clock(tmp_path):
    # The file orders a control change before the clock change at the same
    # timestamp. The write must use the address and byte from the prior step.
    vcd = tmp_path / "activity.vcd"
    vcd.write_text("""$timescale
  1ps
$end
$scope module power_tb $end
$scope module dut $end
$var wire 1 ! clk $end
$scope module lane0.sram_hi $end
$var wire 1 A A_CLK $end
$var wire 1 B A_MEN $end
$var wire 1 C A_WEN $end
$var wire 1 D A_REN $end
$var wire 8 E A_ADDR $end
$var wire 32 F A_BM $end
$var wire 32 G A_DIN $end
$upscope $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
0A
1B
1C
0D
b101 E
b11111111 F
b10100101 G
#8333
b110 E
0C
1D
1A
1!
#16666
0!
0A
#24999
1!
1A
#33332
$dumpoff
""")
    count, edges, ops = operations(vcd, ["lane0.sram_hi"])
    assert count == 2
    assert edges == {(1, 1, 0): 1, (1, 0, 1): 1}
    assert ops == [[1, "lane0", 5, 1, 255 << 32, 165 << 32], [2, "lane0", 6, 0, 0, 0]]
    vcd.write_text(vcd.read_text().replace("10100101", "x0100101"))
    with pytest.raises(ValueError, match="Unknown write data"):
        operations(vcd, ["lane0.sram_hi"])


def test_only_clock_power_removed(tmp_path):
    lib = tmp_path / "memory.lib"
    target = tmp_path / "test.lib"
    source = "1e-12 * J/toggle\npin(A_CLK) {\n"
    for i, bits in enumerate(itertools.product((0, 1), repeat=3)):
        cond = " & ".join(("" if bit else "!") + pin
                          for bit, pin in zip(bits, ("A_MEN", "A_WEN", "A_REN")))
        source += ('internal_power() {\n'
                   f'when : "{cond}";\n'
                   f'rise_power("scalar") {{ values ({i}.25); }}\n'
                   'fall_power("scalar") { values (0); }\n}\n')
    source += "}\npin(A_DIN[31:0]) { values (6.25); }\n"
    lib.write_text(source)
    table = zero_clock(lib, target)
    assert table[1, 0, 1] == 5.25
    assert table[1, 1, 0] == 6.25
    assert lib.read_text() == source
    assert target.read_text().count("values (0)") == 16
    assert target.read_text().count("values (6.25)") == 1
    with pytest.raises(ValueError, match="overwrite"):
        zero_clock(lib, lib)
