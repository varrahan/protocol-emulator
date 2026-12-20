// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// One independent match-action table and its persistent execution context.
// At an active edge the current actions commit and the SRAM samples the
// selected successor address. The successor is evaluated during the next cycle.
module protocol_channel (
    input  wire       clk, reset,
    input  wire [3:0] pins, prev,
    output reg  [3:0] drive, oe,
    input  wire [2:0] cmd,
    input  wire [3:0] data,
    input  wire       request, start_pair, peer,
    output wire       ready,
    output reg        running, reject, mark,
    output reg  [3:0] reply
);
    localparam [3:0] PULL=1, PUSH=2, LOAD=3, COPY=4, SET_COUNT=5,
                     DEC=6, DISPATCH=7, HALT=8, MARK=9;
    localparam [3:0] SAVE=10, RESTORE=11, XOR_RX=12, ADD_RX=13, CMP_RX=14, WATCH=15;
    reg [7:0] scratch[0:3];
    reg equal;
    reg [7:0] pc, tx, rx, count;
    reg [15:0] age;
    reg fault, done;

    // The host can only append complete entries to a stopped channel.
    // A contiguous valid prefix avoids resetting SRAM or running stale words.
    reg [59:0] partial;
    reg [3:0] nibbles;
    reg [7:0] last;
    reg loaded;
    wire full = loaded && (&last);
    assign ready = !running && loaded && (nibbles == 0);
    wire clear = request && cmd == 1 && data == 0;
    wire stop = request && cmd == 1 && data == 2;
    wire start = start_pair || (request && cmd == 1 && data == 1 && ready);
    wire append = request && cmd == 2 && !running && !full;
    wire write_word = append && (&nibbles);
    wire [7:0] write_addr = loaded ? last + 8'd1 : 8'd0;

    // The word counters and partial word only change on accepted loader
    // writes, CLEAR and reset. A stopped channel can always accept a load.
    wire loader_clk;
    sg13cmos5l_lgcp_1 loader_gate (
        .CLK(clk), .GATE(reset || clear || append), .GCLK(loader_clk)
    );
    always @(posedge loader_clk) begin
        if (reset || clear) begin
            nibbles <= 0;
            loaded <= 0;
            last <= 0;
        end else if (append) begin
            nibbles <= nibbles + 4'd1;
            if (write_word) begin
                loaded <= 1;
                last <= write_addr;
            end
        end
    end

    always @(posedge loader_clk) begin
        if (reset || clear)
            partial <= 0;
        else
            partial <= {partial[55:0], data};
    end

    wire [63:0] rule;
    wire [7:0] hit = rule[63:56];
    wire [7:0] miss = rule[55:48];
    wire invert = rule[47];
    wire [2:0] key = rule[46:44];
    wire [15:0] arg = rule[43:28];
    wire [7:0] pin_ops = rule[27:20];
    wire [1:0] out_sel = rule[19:18];
    wire [1:0] out_op = rule[17:16];
    wire [1:0] in_sel = rule[15:14];
    wire [1:0] in_op = rule[13:12];
    wire [3:0] aux = rule[11:8];
    wire [7:0] imm = rule[7:0];

    // WATCH is a dedicated row format. Its two independent comparators
    // remain active across ordinary branches, transfers and self-loops.
    reg [7:0] abort_mask, abort_value, abort_pc, timeout_pc;
    reg [15:0] remaining;
    reg [1:0] cause;
    wire counting = |remaining;
    wire armed = (|abort_mask) || counting;
    wire pin_event = (|abort_mask) &&
                     ((({prev,pins} ^ abort_value) & abort_mask) == 0);
    wire timeout = remaining == 1;
    wire preempt = pin_event || timeout;
    wire [7:0] handler = pin_event ? abort_pc : timeout_pc;
    wire control = aux == WATCH;
    wire watch = control && !rule[12];
    wire extended = control && rule[12];
    wire [2:0] kind = imm[3:1];
    wire arm_capture = extended && kind == 3;
    wire read_capture = extended && kind == 5;
    wire transfer = extended && kind != 3 && kind != 5;
    wire [1:0] ck_pin = rule[20:19];
    wire [1:0] tx_pin = rule[18:17];
    wire [1:0] rx_pin = rule[16:15];
    wire [1:0] cs_pin = rule[54:53];
    wire tx_bit = imm[7] ? tx[0] : tx[7];
    wire busy, finished, malformed, send_bit, sample_bit, shift_tx;
    wire clock_update, clock_value, clock_enable;
    wire issue = running && transfer && !busy;
    wire [15:0] width;
    wire captured, overflow, measuring, measuring_armed;
    wire capture_ready = captured && !measuring_armed;

    // Eight-entry queues decouple wire timing from host access.
    wire [7:0] tx_mail, rx_mail;
    wire [3:0] tx_used, rx_used;
    wire tx_full, tx_valid, rx_full, rx_valid;
    reg half_tx;
    reg [3:0] tx_low;
    wire pop = request && cmd == 6 && rx_valid;
    wire [3:0] status = {fault, done, !tx_full, rx_valid};
    always @* begin
        reply = status;
        reject = 0;
        case (cmd)
            0: reply = status;
            1: case (data)
                   0, 2: reject = 0;
                   1: reject = !ready;
                   3: reject = !start_pair;
                   4: reply = {overflow, captured, measuring, measuring_armed};
                   5: reply = width[3:0];
                   6: reply = width[7:4];
                   7: reply = width[11:8];
                   8: reply = width[15:12];
                   default: reject = 1;
               endcase
            2: reject = running || full;
            3: reject = tx_full;
            4: reject = tx_full || !half_tx;
            5: begin reply = rx_mail[3:0]; reject = !rx_valid; end
            6: begin reply = rx_mail[7:4]; reject = !rx_valid; end
            7: case (data)
                   0: reply = status;
                   1: reply = pc[3:0];
                   2: reply = pc[7:4];
                   3: reply = pins;
                   4: reply = oe;
                   5: reply = drive;
                   6: reply = count[3:0];
                   7: reply = count[7:4];
                   8: reply = nibbles;
                   9: reply = last[3:0];
                   10: reply = last[7:4];
                   11: reply = {ready, loaded, mark, peer};
                   12: reply = tx_used;
                   13: reply = rx_used;
                   14: reply = {equal, armed, cause};
                   15: reply = 4'd3;  // protocol engine revision
                   default: reject = 1;
               endcase
        endcase
    end

    // Comparisons are local to the active row. A miss can chain to another
    // classifier or self-loop without repeating any side effects.
    reg predicate;
    always @* begin
        case (key)
            0: predicate = 1'b1;
            1: predicate = ((({prev,pins} ^ arg[7:0]) & arg[15:8]) == 0);
            2: predicate = age >= arg;
            3: predicate = tx_valid;
            4: predicate = !rx_full;
            5: predicate = (((rx ^ arg[7:0]) & arg[15:8]) == 0);
            6: predicate = count != 0;
            7: predicate = arg[1] ? captured : (arg[0] ? equal : peer);
        endcase
    end
    // The entire descriptor, including the nominal miss byte, is data.
    // Park PC and hold the SRAM output while a transfer is in flight.
    wire matched = control || (predicate ^ invert);
    wire parked = transfer && !finished;
    wire fetch = preempt || (!parked && (matched || miss != pc));
    wire [7:0] match_addr = (aux == DISPATCH) ? (hit | (rx & imm)) : hit;
    wire [7:0] successor = preempt ? handler : (matched ? match_addr : miss);
    wire [7:0] address = write_word ? write_addr : (running ? successor : 8'd0);

    // Disabled cycles use the zero-access MEN=REN=WEN=0 combination
    // characterized by the IHP memory. DOUT holds its last fetched row.
    wire read_word = start || (running && fetch);
    // The first read at START primes row zero. The register holding the
    // current address advances in lockstep with the synchronous SRAM.
    RM_IHPSG13_1P_256x64_c2_bm_bist sram (
        .A_CLK(clk), .A_ADDR(address), .A_DIN({partial, data}), .A_DOUT(rule),
        .A_MEN(read_word || write_word), .A_WEN(write_word),
        .A_REN(read_word), .A_DLY(1'b1), .A_BM(64'hffffffffffffffff),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'b0),
        .A_BIST_DIN(64'b0), .A_BIST_BM(64'b0)
    );

    reg [7:0] next_rx;
    always @* begin
        case (in_op)
            0: next_rx = rx;
            1: next_rx = {rx[6:0], pins[in_sel]};
            2: next_rx = {pins[in_sel], rx[7:1]};
            3: next_rx = 0;
        endcase
    end

    // Preemption cancels even a HALT or a transfer that would have faulted.
    // Bounds always apply to the address actually taken, including handlers.
    wire halt_hit = !preempt && matched && aux == HALT;
    // Compare the candidate destinations in parallel, before selecting
    // one. This removes a full comparator from the late action-enable path.
    wire invalid = preempt ? (handler > last) :
        (matched ? ((!halt_hit && match_addr > last) ||
                    (aux == PULL && !tx_valid) || (aux == PUSH && rx_full && !pop) ||
                    (transfer && malformed) || (read_capture && !capture_ready)) :
                   (miss > last));
    wire commit = running && !stop && !clear && !invalid && !preempt &&
                  !halt_hit && !control && matched;
    wire cancel = !running || invalid || halt_hit || preempt;
    wire initialize = reset || clear || start || stop;
    // A failed predicate that loops on itself has no visible action. Wake
    // on the first match, branch or interrupt, even for a matched self-loop.
    // During a transfer the timing bank runs independently. Only its issue,
    // pin/shift actions and completion can modify the execution registers.
    wire exec_clk, timing_clk;
    wire transfer_action = !busy || finished || clock_update || shift_tx || sample_bit;
    // FIFO heads, pointers, counts and TX staging share this branch.
    // Program PULL/PUSH already wake it. Host writes and pops also need a
    // pulse, including while stopped. A status or peek does not consume data.
    wire host_fifo = request && (cmd == 3 || cmd == 4 || cmd == 6);
    wire exec_enable = initialize || host_fifo || (running && (preempt ||
        (transfer ? transfer_action : (matched || miss != pc))));
    sg13cmos5l_lgcp_1 exec_gate (
        .CLK(clk), .GATE(exec_enable), .GCLK(exec_clk)
    );

    // The age predicate and phase sequencer are mutually exclusive. Clear
    // age on leaving a timed row so other predicates never need this clock.
    wire timed_row = !control && key == 2;
    wire timing_enable = initialize || (running && (transfer || timed_row));
    sg13cmos5l_lgcp_1 timing_gate (
        .CLK(clk), .GATE(timing_enable), .GCLK(timing_clk)
    );
    always @(posedge timing_clk) begin
        if (initialize || !timed_row || preempt || matched || miss != pc)
            age <= 0;
        else if (!(&age))
            age <= age + 16'd1;
    end

    // Only the countdown needs every edge of a deadline. A zero-timeout
    // WATCH can still clear a live counter. A pin-only guard needs no ticks.
    wire watchdog_clk;
    wire watchdog_enable = initialize ||
        (running && (counting || (watch && (|rule[47:32]))));
    sg13cmos5l_lgcp_1 watchdog_gate (
        .CLK(clk), .GATE(watchdog_enable), .GCLK(watchdog_clk)
    );
    always @(posedge watchdog_clk) begin
        if (initialize || cancel)
            remaining <= 0;
        else if (watch)
            remaining <= rule[47:32];
        else
            remaining <= remaining - 16'd1;
    end

    // A pending deadline alone must not clock the capture/ALU bank. The
    // combinational event checks wake it on the exact cancellation edge.
    wire context_clk;
    wire context_enable = initialize || (running &&
        (cancel || measuring_armed || (!busy && matched && aux >= SAVE)));
    sg13cmos5l_lgcp_1 context_gate (
        .CLK(clk), .GATE(context_enable), .GCLK(context_clk)
    );

    serial_transfer sequencer (
        .clk(timing_clk), .config_clk(context_clk), .cancel(initialize || cancel), .issue(issue),
        .tx_bit(tx_bit), .pins(pins), .prev(prev), .fields(rule[55:13]),
        .flags(imm), .busy(busy), .finish(finished), .malformed(malformed),
        .send_bit(send_bit), .sample_bit(sample_bit), .shift_tx(shift_tx),
        .clock_update(clock_update), .clock_value(clock_value), .clock_enable(clock_enable)
    );
    pulse_capture capture (
        .clk(context_clk), .reset(initialize), .arm(arm_capture), .cancel(cancel),
        .pins(pins), .prev(prev), .source(ck_pin), .polarity(rule[14]),
        .minimum(rule[47:32]), .width(width), .valid(captured),
        .overflow(overflow), .armed(measuring_armed), .measuring(measuring)
    );

    // First comparison is on the clock after WATCH. Pin abort has priority
    // on the last clock of the window. Record the cause until rearmed.
    always @(posedge context_clk) begin
        if (reset || clear || start || stop) begin
            abort_mask <= 0;
            abort_value <= 0;
            abort_pc <= 0;
            timeout_pc <= 0;
            cause <= 0;
        end else if (running) begin
            if (preempt || invalid || halt_hit) begin
                abort_mask <= 0;
                if (preempt)
                    cause <= pin_event ? 2'd1 : 2'd2;
            end else if (watch) begin
                abort_mask <= rule[31:24];
                abort_value <= rule[23:16];
                abort_pc <= miss;
                timeout_pc <= imm;
                cause <= 0;
            end
        end
    end

    wire enqueue = request && cmd == 4 && !tx_full && half_tx;
    always @(posedge exec_clk) begin
        if (reset || clear) begin
            tx_low <= 0;
            half_tx <= 0;
        end else if (request && cmd == 3 && !tx_full) begin
            tx_low <= data;
            half_tx <= 1;
        end else if (enqueue)
            half_tx <= 0;
    end

    queue8 txq (.clk(clk), .control_clk(exec_clk), .clear(reset || clear),
        .push(enqueue), .pop(commit && aux == PULL), .din({data, tx_low}),
        .front(tx_mail), .full(tx_full), .valid(tx_valid), .count(tx_used));
    queue8 rxq (.clk(clk), .control_clk(exec_clk), .clear(reset || clear),
        .push(commit && aux == PUSH), .pop(pop), .din(next_rx),
        .front(rx_mail), .full(rx_full), .valid(rx_valid), .count(rx_used));

    // Stateful actions include this row's sample. A later row can test equal.
    wire [1:0] sel = imm[1:0];
    wire [7:0] operand = scratch[sel];
    integer j;
    always @(posedge context_clk) begin
        if (reset || clear || start || stop) begin
            for (j=0; j<4; j=j+1)
                scratch[j] <= 0;
            equal <= 0;
        end else if (commit) begin
            case (aux)
                SAVE: scratch[sel] <= next_rx;
                XOR_RX: scratch[sel] <= operand ^ next_rx;
                ADD_RX: scratch[sel] <= operand + next_rx;
                CMP_RX: equal <= operand == next_rx;
                default: ;
            endcase
        end
    end

    integer i;
    always @(posedge exec_clk) begin
        if (reset || clear || stop || start) begin
            running <= !reset && start;
            fault <= 0;
            done <= 0;
            mark <= 0;
            pc <= 0;
            count <= 0;
            rx <= 0;
            tx <= 0;
            drive <= 0;
            oe <= 0;
        end else if (running) begin
            if (invalid || halt_hit) begin
                running <= 0;
                fault <= invalid;
                done <= !invalid;
                oe <= 0;
                drive <= 0;
                mark <= 0;
            end else if (preempt) begin
                pc <= handler;
                oe <= 0;
                drive <= 0;
                mark <= 0;
            end else if (extended) begin
                if (!parked)
                    pc <= successor;
                if (read_capture)
                    rx <= imm[0] ? width[15:8] : width[7:0];
                if (transfer) begin
                    if (issue && kind == 0 && rule[55]) begin
                        oe[cs_pin] <= 1;
                        drive[cs_pin] <= 0;
                    end
                    if (issue && kind == 1) begin
                        oe[ck_pin] <= 0;
                        drive[ck_pin] <= 0;
                    end
                    if (clock_update) begin
                        oe[ck_pin] <= clock_enable;
                        drive[ck_pin] <= clock_value;
                    end
                    if (sample_bit)
                        rx <= imm[7] ? {pins[rx_pin], rx[7:1]} : {rx[6:0], pins[rx_pin]};
                    if (shift_tx)
                        tx <= imm[7] ? {1'b0, tx[7:1]} : {tx[6:0], 1'b0};
                    if (send_bit) begin
                        drive[tx_pin] <= !imm[0] && tx_bit;
                        oe[tx_pin] <= !imm[0] || !tx_bit;
                    end
                    if (finished && imm[5] && rule[53] && kind != 0) begin
                        oe[tx_pin] <= 0;
                        drive[tx_pin] <= 0;
                    end
                end
            end else begin
                pc <= successor;
                if (matched && !watch) begin
                    rx <= next_rx;
                    for (i=0; i<4; i=i+1) begin
                        case (pin_ops[2*i +: 2])
                            1: begin oe[i] <= 1; drive[i] <= 0; end
                            2: begin oe[i] <= 1; drive[i] <= 1; end
                            3: begin oe[i] <= 0; drive[i] <= 0; end
                            default: ;
                        endcase
                    end
                    // Serial output overrides the static action on that pin.
                    if (out_op != 0) begin
                        oe[out_sel] <= (out_op != 3) || !tx[7];
                        drive[out_sel] <= (out_op == 3) ? 1'b0 :
                                          (out_op == 2) ? tx[0] : tx[7];
                        tx <= (out_op == 2) ? {1'b0, tx[7:1]} : {tx[6:0], 1'b0};
                    end
                    case (aux)
                        RESTORE:   tx <= operand;
                        PULL:      tx <= tx_mail;
                        PUSH:      rx <= 0;
                        LOAD:      tx <= imm;
                        COPY:      tx <= next_rx;
                        SET_COUNT: count <= imm;
                        DEC:       count <= count - 8'd1;
                        MARK:      mark <= imm[0];
                        default: ;
                    endcase
                end
            end
        end
    end
endmodule

// Eight logical entries. The registered front bypasses the backing ring on
// an empty push or simultaneous replacement of the only item. The spare
// ring slot keeps read and write addresses distinct on a full pop + push.
module queue8 (
    input wire clk, control_clk, clear, push, pop,
    input wire [7:0] din,
    output reg [7:0] front,
    output reg [3:0] count,
    output wire full, valid
);
    reg [7:0] data[0:7];
    reg [2:0] rd, wr;
    assign valid = count != 0;
    assign full = count == 8;
    wire bypass = !valid || (pop && count == 1);
    // A bypassed byte never touches the ring. Only clock its 64 data
    // flops on an actual write. Occupancy masks uninitialized entries.
    wire store = push && !bypass && !clear;
    wire store_clk;
    sg13cmos5l_lgcp_1 store_gate (
        .CLK(clk), .GATE(store), .GCLK(store_clk)
    );
    always @(posedge store_clk)
        data[wr] <= din;

    always @(posedge control_clk) begin
        if (clear) begin
            wr <= 0;
            rd <= 0;
            count <= 0;
            front <= 0;
        end else begin
            if (push != pop)
                count <= push ? count + 4'd1 : count - 4'd1;
            if (push && bypass)
                front <= din;
            if (pop && count > 1) begin
                front <= data[rd];
                rd <= rd + 3'd1;
            end
            if (push && !bypass)
                wr <= wr + 3'd1;
        end
    end
endmodule
