# SPDX-License-Identifier: Apache-2.0
"""Check the packet field clocks in RTL and the flattened IHP netlist."""
import cocotb
from cocotb.triggers import RisingEdge
from test import Board, Program


@cocotb.test()
async def packet_field_clocks(dut):
    """Exercise all eight field gates, including a cancelled DECODE."""
    board = Board(dut)
    await board.reset()
    fields = ("poly", "seed", "complement", "residue")
    chip = dut.user_project
    if hasattr(chip, "lane0"):
        engines = (chip.lane0.stream, chip.lane1.stream)

        def clock(lane, field):
            return getattr(engines[lane], field + "_clk")

        def word(lane, field):
            return int(getattr(engines[lane], field).value)
    else:
        # Icarus exposes escaped names with dots through VPI iteration.
        nets = {h._name: h for h in chip if ".stream." in h._name}

        def clock(lane, field):
            return nets[f"lane{lane}.stream.{field}_clk"]

        def word(lane, field):
            return sum(int(nets[f"lane{lane}.stream.{field}[{bit}]"].value) << bit
                       for bit in range(32))

    pulses = [[], []]

    async def record(lane, field):
        clk = clock(lane, field)
        while True:
            await RisingEdge(clk)
            pulses[lane].append(field)

    def contents(lane):
        return tuple(word(lane, field) for field in fields)

    tasks = [cocotb.start_soon(record(i, name)) for i in range(2) for name in fields]
    for lane in range(2):
        words = (0xedb88320, 0x12345678 + lane, 0xa55ac33c, 0xdebb20e3)
        program = Program()
        program.crc(32, *words)
        # The next descriptor issues with two ticks left. Timeout coincides
        # with DECODE and must suppress the write to the selected field.
        program.watch(timeout=2, on_timeout="finished")
        program.crc(32, 0x80000001)
        program.label("finished")
        program.emit(op="halt")
        await board.load(lane, program)
        assert contents(lane) == (0,) * 4
        for events in pulses:
            events.clear()
        await board.command(1, 1)
        await board.cycles(56)
        assert await board.command(7, 14) == 2
        assert not pulses[1-lane]
        assert sorted(pulses[lane][:4]) == sorted(fields)  # Start resets every word.
        assert pulses[lane][4:] == list(fields)
        assert contents(lane) == words
        pulses[lane].clear()
        await board.command(1, 0)
        assert sorted(pulses[lane]) == sorted(fields)
        assert contents(lane) == (0,) * 4
    for task in tasks:
        task.cancel()


@cocotb.test()
async def packet_bank_clocks(dut):
    """Count write pulses on both lanes, including turnaround, SE0 and gap ticks."""
    from power_program import program, receive_wave

    board = Board(dut)
    await board.reset()
    chip = dut.user_project
    banks = ("setup", "bytes", "report", "symbol")
    counts = [[0] * len(banks) for _ in range(2)]
    if hasattr(chip, "lane0"):
        engines = (chip.lane0.stream, chip.lane1.stream)
        clocks = [[getattr(engine, name + "_clk") for name in banks] for engine in engines]
    else:
        nets = {h._name: h for h in chip if ".stream." in h._name}
        clocks = [[nets[f"lane{i}.stream.{name}_clk"] for name in banks] for i in range(2)]

    async def record(lane, bank):
        while True:
            await RisingEdge(clocks[lane][bank])
            counts[lane][bank] += 1

    tasks = [cocotb.start_soon(record(i, b)) for i in range(2) for b in range(len(banks))]
    try:
        for case, expected in (
            ("usb_data", [5, 28, 92, 111]),
            ("ether_frame", [18, 197, 50, 706]),
            ("usb_rx", [3, 22, 207, 106]),
            ("ether_rx", [3, 130, 6, 579]),
        ):
            data = program(case)
            for lane in range(2):
                await board.load(lane, data)
            wave = receive_wave(case) if case.endswith("_rx") else []
            dut.uio_in.value = wave[0] if wave else 0
            await board.command(1, 3)
            for row in counts:
                row[:] = [0] * len(banks)
            if wave:
                for sample in wave:
                    dut.uio_in.value = sample
                    await board.cycles()
            else:
                await board.cycles(4352 if case == "usb_data" else 4272)
            assert counts == [expected, expected], (case, counts)
            await board.cycles(100)
            assert counts == [expected, expected], ("unexpected clocks after packet", case, counts)
    finally:
        for task in tasks:
            task.cancel()
