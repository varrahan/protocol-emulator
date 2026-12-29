// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Packet co-processor. Everything, including external-edge mode, stays in the
// gated core clock domain. SRAM uses a byte mask and one-cycle read latency.
// The caller holds a synthetic descriptor until DONE, leaving the SRAM free.
module packet_engine (
`ifdef USE_POWER_PINS
    inout wire VPWR, VGND,
`endif
    input wire clk, reset, cancel, issue,
    input wire [3:0] command,
    input wire option,
    input wire [55:13] fields,
    input wire [7:0] target, last, tx,
    input wire [3:0] pins,
    input wire [1:0] prev,
    output wire busy, done, bad, sleeping,
    output reg [7:0] resume_pc, result,
    output reg [3:0] status,
    output reg [10:0] size,
    output wire mem_rd, mem_wr,
    output wire [10:0] addr,
    output wire [7:0] wdata,
    input wire [63:0] rdata,
    output wire take, give,
    input wire tx_valid, rx_space,
    input wire [7:0] tx_head,
    output wire owner,
    output wire [3:0] drive, oe
);
    localparam [3:0] CONFIG=0, POLY=1, SEED=2, XOROUT=3, RESIDUE=4,
        RECEIVE=5, SEND=6, STORE=7, READ=8, FILL=9, DRAIN=10, META=11;
    localparam [4:0] IDLE=0, DECODE=1, CHECK=2, COPY_IN=3, COPY_OUT=4,
        PUT=5, GET=6, ARM_TX=7, EMIT=8, EOP=9, TAIL=10, GAP=11,
        ARM_RX=12, SAMPLE=13, SE0=14, VALIDATE=15, COMPLETE=16, FAIL=17,
        WAIT_IDLE=18;
    localparam [2:0] PREFIX=0, IDENT=1, DATA=2, PAD=3, CHECKSUM=4, STOP=5;
    localparam [3:0] OK=0, FRAMING=1, INTEGRITY=2, CAPACITY=3,
        STUFF=4, NO_SYNC=5, BUS_RESET=6, KEEPALIVE=7, COLLISION=8;
    localparam [1:0] NRZ=0, NRZI=1, MANCHESTER=2, EXTERNAL=3;

    reg [4:0] state;
    reg [3:0] op;
    reg flag;
    reg [55:13] arg;
    reg [7:0] source;
    assign busy = state!=IDLE;
    assign bad = state==FAIL;
    assign done = state==COMPLETE || bad;

    // A profile supplies defaults for framing. Raw streams use the same
    // shifter and CRC feedback with software-supplied masks and initial state.
    reg [1:0] mode;
    reg framed, msb, invert_line, sync_enable, collision_check;
    reg [2:0] run_limit;
    reg [7:0] period, delimiter, turn, cooldown;
    reg [5:0] width;
    reg [31:0] poly, seed, complement, residue;
    wire usb = framed && mode==NRZI;
    wire ether = framed && (mode==MANCHESTER || mode==EXTERNAL);
    wire external_clock = mode==EXTERNAL;
    wire man = mode==MANCHESTER;
    wire coded = mode==NRZI;
    assign sleeping = !busy && cooldown==0;

    // Byte addresses grow upwards. The last instruction row is inclusive.
    reg [10:0] cursor, left, received_base;
    reg [7:0] pending;
    reg [2:0] lane;
    reg read_pipe, queued;
    reg [31:0] literal;
    reg [7:0] pid, received_pid;
    reg [10:0] total;
    reg valid;
    wire [10:0] start_addr = arg[23:13];
    wire [10:0] requested = arg[34:24];
    wire reuse_length = flag && (op==DRAIN || op==SEND);
    wire [10:0] length = reuse_length ? size :
                         op==STORE ? (flag ? 11'd1 : 11'd4) :
                         op==READ ? 11'd1 : requested;
    wire [11:0] limit = {1'b0,start_addr} + {1'b0,length};
    wire [7:0] selected_pid = arg[43] ? source : arg[42:35];
    wire [7:0] ram_byte = rdata[lane*8+:8];
    wire fetching = state==ARM_TX || state==EMIT || state==COPY_OUT || state==GET;
    wire tx_prefetch = fetching && left!=0 && !queued && !read_pipe;
    assign mem_rd = tx_prefetch;
    assign take = state==COPY_IN && tx_valid;
    assign give = state==COPY_OUT && queued && rx_space;
    reg rx_write;
    reg [7:0] rx_byte;
    assign mem_wr = take || state==PUT || rx_write;
    assign addr = cursor;
    assign wdata = state==PUT ? literal[7:0] : take ? tx_head :
                   rx_write ? rx_byte : pending;

    reg [2:0] phase, bitno, ones, prefix_left;
    reg [7:0] shift, ticks;
    reg [5:0] trailer;
    reg [31:0] crc;
    reg level, launched;
    wire token = usb && pid[1:0]==1;
    wire data_pid = usb && pid[1:0]==3;
    wire handshake = usb && pid[1:0]==2;
    wire [5:0] crc_width = usb ? (token ? 6'd5 : data_pid ? 6'd16 : 6'd0) :
                           ether ? 6'd32 : width;
    wire [31:0] taps = usb ? (token ? 32'h14 : 32'ha001) :
                        ether ? 32'hedb88320 : poly;
    wire [31:0] final_xor = framed ? 32'hffffffff : complement;
    wire [31:0] expected = usb ? (token ? 32'h06 : 32'hb001) :
                            ether ? 32'hdebb20e3 : residue;

    // The serializer updates the CRC once per information bit. Stuffed
    // transitions and sync/PID bytes are excluded. Preload the next byte
    // while the current octet shifts, even at the minimum programmed period.
    wire [7:0] active_byte = bitno!=0 ? shift :
        phase==PREFIX ? (usb ? 8'h80 : ether ? (prefix_left==0 ? 8'hd5 : 8'h55) : delimiter) :
        phase==IDENT ? pid : phase==PAD ? 8'd0 : pending;
    wire payload_bit = msb ? active_byte[7] : active_byte[0];
    wire tx_bit = phase==CHECKSUM ? crc[0] : payload_bit;
    wire stuffing = run_limit!=0 && ones==run_limit;
    wire wire_bit = !stuffing && tx_bit;
    wire rising = pins[0] && !prev[0];
    wire tick = external_clock ? rising : ticks==0;
    wire [7:0] half_period = period >> 1;
    wire [7:0] reload = period-1'b1;

    // The two-stage synchronizer and pin history settle on the rising edge.
    // Launch SNI halfway to the next rising edge, before the serializer
    // consumes the same tick and advances the shifter and CRC. Keep both
    // pins registered through the entire bit, including the final FCS bit.
    reg sni_enable, sni_data;
    wire sni_tx = external_clock && state==EMIT;
    always @(negedge clk) begin
        if (!sni_tx || reset || cancel || (collision_check && pins[3]) ||
            (rising && phase==STOP)) begin
            sni_enable <= 0;
            sni_data <= 0;
        end else if (rising) begin
            sni_enable <= 1;
            sni_data <= wire_bit ^ invert_line;
        end
    end

    // A Pmod transceiver supplies the electrical interface. P2 is TX enable
    // in USB and SNI modes. A board pull-down is required on a released EN.
    // Select the packet driver before the first external tick. Only TXD and
    // TX_EN depend on the falling-edge registers, including their release.
    assign owner = (state==EMIT && (external_clock || launched)) ||
                   state==EOP || state==TAIL;
    assign oe = !owner ? 4'd0 : usb ? 4'b0111 :
        external_clock ? {1'b0,sni_enable,sni_enable,1'b0} : 4'b0011;
    wire line = level ^ invert_line;
    assign drive = !owner ? 4'd0 :
        usb ? {2'b01, state!=EOP && !level, level} :
        external_clock ? {1'b0,sni_enable,sni_data,1'b0} : {2'b00,1'b1,line};

    // All inputs have already passed through two synchronizer flops. A
    // Manchester midpoint has a transition every bit. Boundary transitions
    // are ignored. NRZI timing is re-centered on accepted state changes.
    wire carrier = external_clock ? pins[2] : pins[1];
    wire rx_line = (external_clock ? pins[1] : pins[0]) ^ invert_line;
    wire transition = pins[0]!=prev[0];
    wire usb_idle = pins[1:0]==2'b10;
    wire usb_zero = pins[1:0]==0;
    wire usb_start = prev[1:0]==2'b10 && pins[1:0]==2'b01;
    wire [7:0] quarter = period >> 2;
    wire middle = transition && ticks<=quarter;
    wire sample_now = external_clock ? rising : man ? middle :
                      ticks==0 && (!coded || !transition);
    wire sample_bit = coded ? rx_line==level : rx_line;
    wire [7:0] incoming = msb ? {shift[6:0],sample_bit} : {sample_bit,shift[7:1]};
    wire feedback_bit = (state==SAMPLE || state==ARM_RX) ? sample_bit : payload_bit;
    wire [31:0] update_crc = (crc >> 1) ^ ({32{feedback_bit ^ crc[0]}} & taps);
    wire [2:0] next_ones = wire_bit ? ones+1'b1 : 0;
    wire [2:0] next_rx_ones = sample_bit ? ones+1'b1 : 0;
    reg [7:0] zero_time;
    reg [3:0] problem;
    wire [10:0] excluded = token ? 11'd0 : {8'd0,crc_width[5:3]};
    wire [10:0] payload_size = total-excluded;
    wire [10:0] max_body = ether ? 11'd1518 : usb ? (data_pid ? 11'd10 :
                                        token ? 11'd2 : 11'd0) : 11'd2047;
    wire pid_ok = pid[7:4]==~pid[3:0] && pid[1:0]!=0;
    wire [7:0] stored_pid = received_pid;
    wire [7:0] requested_meta = arg[15:13]==0 ? {4'd0,status} :
        arg[15:13]==1 ? size[7:0] : arg[15:13]==2 ? {5'd0,size[10:8]} :
        arg[15:13]==3 ? stored_pid : arg[15:13]==4 ? {7'd0,valid} :
        arg[15:13]==5 ? received_base[7:0] : {5'd0,received_base[10:8]};

    // Clock the byte counter only for initialization and complete bytes.
    // Its data path is an unconditional increment or a synchronous clear.
    // Removing the hold mux avoids a factored Q / !Q feedback term that
    // otherwise propagates an unknown low bit through a gate-level reset.
    wire tx_octet = bitno==7 || (phase==DATA && token && total==1 && bitno==2);
    wire tx_advance = state==EMIT && tick && !stuffing && tx_octet &&
                      (phase==DATA || phase==PAD);
    wire rx_advance = (state==SAMPLE || (state==ARM_RX && !usb)) &&
                      (usb ? !usb_zero : carrier) && sample_now && !stuffing &&
                      phase==DATA && bitno==7 && left!=0 && total!=max_body;
    // One write pulse per 32-bit field. Reset opens all four gates.
    // Cancellation leaves configuration intact, even during decode.
    wire configure = !cancel && state==DECODE;
    wire poly_clk;
    sg13cmos5l_lgcp_1 poly_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(reset || (configure && op==POLY)), .GCLK(poly_clk)
    );
    always @(posedge poly_clk)
        poly <= reset ? 32'b0 : arg[44:13];

    wire seed_clk;
    sg13cmos5l_lgcp_1 seed_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(reset || (configure && op==SEED)), .GCLK(seed_clk)
    );
    always @(posedge seed_clk)
        seed <= reset ? 32'b0 : arg[44:13];

    wire complement_clk;
    sg13cmos5l_lgcp_1 complement_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(reset || (configure && op==XOROUT)), .GCLK(complement_clk)
    );
    always @(posedge complement_clk)
        complement <= reset ? 32'b0 : arg[44:13];

    wire residue_clk;
    sg13cmos5l_lgcp_1 residue_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(reset || (configure && op==RESIDUE)), .GCLK(residue_clk)
    );
    always @(posedge residue_clk)
        residue <= reset ? 32'b0 : arg[44:13];

    wire count_clk;
    sg13cmos5l_lgcp_1 count_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(reset || state==DECODE || tx_advance || rx_advance),
        .GCLK(count_clk)
    );
    always @(posedge count_clk) begin
        if (reset || state==DECODE)
            total <= 0;
        else
            total <= total+1'b1;
    end

    reg late;
    reg [6:0] gaps;

    // Compute next state from registered values only. Each write bank has
    // a clock enable that covers every transition in the shared FSM.
    reg [55:13] arg_d;
    reg [2:0] bitno_d;
    reg collision_check_d;
    reg [7:0] cooldown_d;
    reg [31:0] crc_d;
    reg [10:0] cursor_d;
    reg [7:0] delimiter_d;
    reg flag_d;
    reg framed_d;
    reg [6:0] gaps_d;
    reg invert_line_d;
    reg [2:0] lane_d;
    reg late_d;
    reg launched_d;
    reg [10:0] left_d;
    reg level_d;
    reg [31:0] literal_d;
    reg [1:0] mode_d;
    reg msb_d;
    reg [2:0] ones_d;
    reg [3:0] op_d;
    reg [7:0] pending_d;
    reg [7:0] period_d;
    reg [2:0] phase_d;
    reg [7:0] pid_d;
    reg [2:0] prefix_left_d;
    reg [3:0] problem_d;
    reg queued_d;
    reg read_pipe_d;
    reg [10:0] received_base_d;
    reg [7:0] received_pid_d;
    reg [7:0] result_d;
    reg [7:0] resume_pc_d;
    reg [2:0] run_limit_d;
    reg [7:0] rx_byte_d;
    reg rx_write_d;
    reg [7:0] shift_d;
    reg [10:0] size_d;
    reg [7:0] source_d;
    // Keep the transition decode separate from the synchronous clear. An
    // unread SRAM output can otherwise reconverge through both polarities
    // of a decode term and leave a state bit unknown in gate simulation.
    (* keep *) reg [4:0] state_d;
    wire clear_state = reset || cancel;
    reg [3:0] status_d;
    reg sync_enable_d;
    reg [7:0] ticks_d;
    reg [5:0] trailer_d;
    reg [7:0] turn_d;
    reg valid_d;
    reg [5:0] width_d;
    reg [7:0] zero_time_d;

    // Configuration and the latched descriptor change at issue or decode.
    wire setup_clk;
    wire setup_enable = reset || (!cancel && (
        (state==IDLE && issue) || (state==DECODE && (op==CONFIG || op==POLY))));
    sg13cmos5l_lgcp_1 setup_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(setup_enable), .GCLK(setup_clk));
    always @(posedge setup_clk) begin
        op <= op_d;
        flag <= flag_d;
        arg <= arg_d;
        source <= source_d;
        resume_pc <= resume_pc_d;
        mode <= mode_d;
        framed <= framed_d;
        msb <= msb_d;
        invert_line <= invert_line_d;
        sync_enable <= sync_enable_d;
        collision_check <= collision_check_d;
        run_limit <= run_limit_d;
        period <= period_d;
        delimiter <= delimiter_d;
        turn <= turn_d;
        width <= width_d;
    end

    // SRAM responses can arrive between symbol ticks.
    wire bytes_clk;
    wire bytes_enable = reset || (!cancel && (
        state==DECODE || mem_rd || mem_wr || read_pipe || rx_advance));
    sg13cmos5l_lgcp_1 bytes_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(bytes_enable), .GCLK(bytes_clk));
    always @(posedge bytes_clk) begin
        cursor <= cursor_d;
        left <= left_d;
        lane <= lane_d;
        literal <= literal_d;
        pending <= pending_d;
        rx_byte <= rx_byte_d;
    end

    // Share the result bank with USB SE0 timing and turnaround. Cancel
    // must clear an in-flight cooldown even if the descriptor is aborted.
    wire report_clk;
    wire report_enable = reset || cooldown!=0 || (!cancel && (
        (state==IDLE && issue) || state==DECODE || state==CHECK ||
        state==VALIDATE || state==GET ||
        (state==EMIT && external_clock && collision_check && pins[3]) ||
        ((state==ARM_RX || state==SAMPLE) && phase==IDENT && bitno==7 && sample_now) ||
        ((state==ARM_RX || state==SAMPLE) && usb && usb_zero) ||
        state==SE0 || (state==TAIL && ticks==0)));
    sg13cmos5l_lgcp_1 report_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(report_enable), .GCLK(report_clk));
    always @(posedge report_clk) begin
        result <= result_d;
        status <= status_d;
        size <= size_d;
        valid <= valid_d;
        received_base <= received_base_d;
        received_pid <= received_pid_d;
        zero_time <= zero_time_d;
        cooldown <= cooldown_d;
    end

    // Advance the gap counter on the same bit cadence as the shifter.
    wire symbol_clk;
    wire symbol_enable = reset || (!cancel && (
        (state==GAP && tick) || state==DECODE || state==CHECK ||
        (state==EMIT && tick) || ((state==ARM_RX || state==SAMPLE) && sample_now)));
    sg13cmos5l_lgcp_1 symbol_gate (
`ifdef USE_POWER_PINS
        .VDD(VPWR), .VSS(VGND),
`endif
        .CLK(clk), .GATE(symbol_enable), .GCLK(symbol_clk));
    always @(posedge symbol_clk) begin
        phase <= phase_d;
        prefix_left <= prefix_left_d;
        pid <= pid_d;
        ones <= ones_d;
        shift <= shift_d;
        bitno <= bitno_d;
        trailer <= trailer_d;
        crc <= crc_d;
        gaps <= gaps_d;
    end

    // Parent clock retains edge detection, line timing and cancellation.
    always @(posedge clk) begin
        late <= late_d;
        launched <= launched_d;
        level <= level_d;
        problem <= problem_d;
        queued <= queued_d;
        read_pipe <= read_pipe_d;
        rx_write <= rx_write_d;
        state <= clear_state ? IDLE : state_d;
        ticks <= ticks_d;
    end

    always @* begin
        arg_d = arg;
        bitno_d = bitno;
        collision_check_d = collision_check;
        cooldown_d = cooldown;
        crc_d = crc;
        cursor_d = cursor;
        delimiter_d = delimiter;
        flag_d = flag;
        framed_d = framed;
        gaps_d = gaps;
        invert_line_d = invert_line;
        lane_d = lane;
        late_d = late;
        launched_d = launched;
        left_d = left;
        level_d = level;
        literal_d = literal;
        mode_d = mode;
        msb_d = msb;
        ones_d = ones;
        op_d = op;
        pending_d = pending;
        period_d = period;
        phase_d = phase;
        pid_d = pid;
        prefix_left_d = prefix_left;
        problem_d = problem;
        queued_d = queued;
        read_pipe_d = read_pipe;
        received_base_d = received_base;
        received_pid_d = received_pid;
        result_d = result;
        resume_pc_d = resume_pc;
        run_limit_d = run_limit;
        rx_byte_d = rx_byte;
        rx_write_d = rx_write;
        shift_d = shift;
        size_d = size;
        source_d = source;
        state_d = state;
        status_d = status;
        sync_enable_d = sync_enable;
        ticks_d = ticks;
        trailer_d = trailer;
        turn_d = turn;
        valid_d = valid;
        width_d = width;
        zero_time_d = zero_time;

        if (clear_state) begin
            cooldown_d = 0;
            rx_write_d = 0;
            read_pipe_d = 0;
            queued_d = 0;
            launched_d = 0;
            if (reset) begin
                // Establish a defined context even before the first link command.
                op_d = 0;
                flag_d = 0;
                arg_d = 0;
                source_d = 0;
                resume_pc_d = 0;
                cursor_d = 0;
                left_d = 0;
                pending_d = 0;
                lane_d = 0;
                literal_d = 0;
                pid_d = 0;
                rx_byte_d = 0;
                phase_d = PREFIX;
                bitno_d = 0;
                ones_d = 0;
                prefix_left_d = 0;
                shift_d = 0;
                ticks_d = 0;
                trailer_d = 0;
                crc_d = 0;
                level_d = 0;
                zero_time_d = 0;
                problem_d = OK;
                late_d = 0;
                gaps_d = 0;
                mode_d = NRZ;
                period_d = 8;
                framed_d = 0;
                msb_d = 0;
                invert_line_d = 0;
                sync_enable_d = 0;
                collision_check_d = 0;
                run_limit_d = 0;
                delimiter_d = 0;
                turn_d = 0;
                width_d = 0;
                size_d = 0;
                valid_d = 0;
                received_pid_d = 0;
                received_base_d = 0;
                status_d = 0;
                result_d = 0;
            end
        end else begin
            if (cooldown!=0) cooldown_d = cooldown-1'b1;
            read_pipe_d = mem_rd;
            rx_write_d = 0;
            if (mem_rd) lane_d = cursor[2:0];
            if (mem_rd || mem_wr) begin
                cursor_d = cursor+1'b1;
                left_d = left-1'b1;
            end
            if (read_pipe) begin
                queued_d = 1;
                pending_d = ram_byte;
            end

            case (state)
                IDLE: if (issue) begin
                    state_d = DECODE;
                    op_d = command;
                    arg_d = fields;
                    flag_d = option;
                    source_d = tx;
                    resume_pc_d = target;
                    queued_d = 0;
                    result_d = 0;
                    launched_d = 0;
                end
                DECODE: begin
                    state_d = COMPLETE;
                    case (op)
                        CONFIG: begin
                            mode_d = arg[14:13];
                            framed_d = arg[15];
                            msb_d = arg[16];
                            invert_line_d = arg[17];
                            run_limit_d = arg[20:18];
                            period_d = arg[28:21];
                            sync_enable_d = arg[29];
                            delimiter_d = arg[37:30];
                            turn_d = arg[45:38];
                            collision_check_d = arg[46];
                            if (arg[28:21]<4 || (arg[14:13]==MANCHESTER && arg[21]) ||
                                (arg[15] && (arg[16] || arg[17] || arg[14:13]==NRZ ||
                                 (arg[14:13]==NRZI ?
                                  (arg[28:21]!=40 || arg[20:18]!=6 || arg[45:38]<80) :
                                  (arg[28:21]!=6 || arg[20:18]!=0)))) ||
                                (arg[20:18]!=0 && arg[14:13]!=NRZI))
                                state_d = FAIL;
                        end
                        POLY: begin
                            width_d = arg[50:45];
                            if (arg[50:45]>32) state_d = FAIL;
                        end
                        // The field clocks above commit these writes.
                        SEED, XOROUT, RESIDUE: begin end
                        META: begin
                            result_d = requested_meta;
                            if (arg[15:13]==7) state_d = FAIL;
                        end
                        RECEIVE, SEND, STORE, READ, FILL, DRAIN: begin
                            cursor_d = start_addr;
                            left_d = length;
                            pid_d = selected_pid;
                            literal_d = flag ? {24'd0,source} : arg[55:24];
                            phase_d = (framed || sync_enable) ? PREFIX : DATA;
                            prefix_left_d = op==RECEIVE ? (framed && !ether ? 0 : 7) : ether ? 7 : 0;
                            ones_d = 0;
                            shift_d = 0;
                            bitno_d = 0;
                            level_d = 0;
                            late_d = 0;
                            problem_d = OK;
                            crc_d = ether ? 32'hffffffff : seed;
                            ticks_d = half_period-1'b1;
                            state_d = CHECK;
                            if (start_addr[10:3]<=last || limit>2048 ||
                                (reuse_length && (!valid || start_addr!=received_base)) ||
                                (length==0 && !(op==SEND && usb) && op!=DRAIN))
                                state_d = FAIL;
                        end
                        default: state_d = FAIL;
                    endcase
                end
                CHECK: case (op)
                    FILL: state_d = COPY_IN;
                    DRAIN: state_d = left==0 ? COMPLETE : COPY_OUT;
                    STORE: state_d = PUT;
                    READ: state_d = GET;
                    RECEIVE: begin
                        state_d = ARM_RX;
                        size_d = 0;
                        status_d = OK;
                        valid_d = 0;
                        received_pid_d = 0;
                        received_base_d = cursor;
                        if (!framed && width[2:0]!=0) state_d = FAIL;
                    end
                    default: begin
                        state_d = ARM_TX;
                        if (usb) begin
                            crc_d = token ? 32'h1f : 32'hffff;
                            if (!pid_ok || (token && left!=2) ||
                                (handshake && left!=0) || (data_pid && left>8))
                                state_d = FAIL;
                        end else if (ether && left>1514) state_d = FAIL;
                    end
                endcase
                COPY_IN: if (take && left==1) state_d = COMPLETE;
                COPY_OUT: if (give) begin
                    queued_d = 0;
                    if (left==0) state_d = COMPLETE;
                end
                PUT: begin
                    literal_d = literal >> 8;
                    if (left==1) state_d = COMPLETE;
                end
                GET: if (queued) begin
                    result_d = pending;
                    state_d = COMPLETE;
                end

                ARM_TX: if ((queued || (left==0 && !read_pipe)) && cooldown==0) begin
                    ticks_d = 0;
                    state_d = EMIT;
                end
                EMIT: begin
                    if (external_clock && collision_check && pins[3]) begin
                        state_d = COMPLETE;
                        status_d = COLLISION;
                        result_d = {4'd0,COLLISION};
                    end else if (!tick) begin
                        if (!external_clock) ticks_d = ticks-1'b1;
                        if (man && ticks==half_period) level_d = !level;
                    end else if (phase==STOP && !stuffing) begin
                        launched_d = 0;
                        level_d = 0;
                        if (usb) begin
                            ticks_d = 79;
                            state_d = EOP;
                        end else if (ether) begin
                            gaps_d = 96;
                            ticks_d = reload;
                            state_d = GAP;
                        end else state_d = COMPLETE;
                    end else begin
                        launched_d = 1;
                        ticks_d = reload;
                        level_d = coded ? level ^ !wire_bit : man ? !wire_bit : wire_bit;
                        ones_d = next_ones;
                        if (!stuffing) begin
                            if (phase==CHECKSUM) begin
                                crc_d = crc>>1;
                                trailer_d = trailer-1'b1;
                                if (trailer==1) phase_d = STOP;
                            end else begin
                                shift_d = msb ? active_byte<<1 : active_byte>>1;
                                bitno_d = bitno+1'b1;
                                if (phase==DATA && bitno==0) begin
                                    queued_d = 0;
                                    if (!queued) state_d = FAIL;
                                end
                                if (phase==DATA || phase==PAD) crc_d = update_crc;
                                if (tx_octet) begin
                                    bitno_d = 0;
                                    case (phase)
                                        PREFIX: if (prefix_left!=0) prefix_left_d = prefix_left-1'b1;
                                                else phase_d = usb ? IDENT : DATA;
                                        IDENT: if (handshake) phase_d = STOP;
                                               else if (data_pid && !queued && left==0) begin
                                                   crc_d = crc ^ final_xor;
                                                   trailer_d = crc_width;
                                                   phase_d = CHECKSUM;
                                               end else phase_d = DATA;
                                        default: begin
                                            if (!queued && left==0 && !read_pipe) begin
                                                if (ether && total<59) phase_d = PAD;
                                                else if (crc_width!=0) begin
                                                    crc_d = update_crc ^ final_xor;
                                                    trailer_d = crc_width;
                                                    phase_d = CHECKSUM;
                                                end else phase_d = STOP;
                                            end
                                        end
                                    endcase
                                end
                            end
                        end
                    end
                end
                EOP: if (ticks!=0) ticks_d = ticks-1'b1;
                     else begin state_d = TAIL; ticks_d = 39; end
                TAIL: if (ticks!=0) ticks_d = ticks-1'b1;
                      else begin state_d = COMPLETE; cooldown_d = turn-40; end
                GAP: if (tick) begin
                         ticks_d = reload;
                         gaps_d = gaps-1'b1;
                         if (gaps==1) state_d = COMPLETE;
                     end else if (!external_clock) ticks_d = ticks-1'b1;

                ARM_RX, SAMPLE: begin
                    if (usb && usb_zero) begin
                        zero_time_d = 1;
                        state_d = SE0;
                    end else if (usb && state==ARM_RX) begin
                        if (usb_start) begin
                            state_d = SAMPLE;
                            ticks_d = half_period-1'b1;
                        end
                    end else if (!usb && !carrier) begin
                        if (state==SAMPLE) state_d = VALIDATE;
                    end else begin
                        state_d = SAMPLE;
                        if (usb && pins[1:0]==3) problem_d = FRAMING;
                        if (man) begin
                            if (middle) begin
                                ticks_d = reload;
                                late_d = 0;
                            end else if (ticks!=0) ticks_d = ticks-1'b1;
                            else if (!late) late_d = 1;
                            else problem_d = FRAMING;
                        end else if (coded && transition) begin
                            ticks_d = half_period-1'b1;
                        end else if (sample_now) ticks_d = reload;
                        else if (!external_clock) ticks_d = ticks-1'b1;

                        if (sample_now) begin
                            level_d = rx_line;
                            ones_d = next_rx_ones;
                            if (stuffing) begin
                                ones_d = 0;
                                if (sample_bit) problem_d = STUFF;
                            end else begin
                                shift_d = incoming;
                                bitno_d = bitno+1'b1;
                                case (phase)
                                    PREFIX: begin
                                        // Sliding search allows a truncated external preamble.
                                        if (usb) begin
                                            if (bitno==7) begin
                                                if (incoming!=8'h80) problem_d = NO_SYNC;
                                                phase_d = IDENT;
                                            end
                                        end else if (incoming==(ether ? 8'hd5 : delimiter) &&
                                                     (prefix_left==0)) begin
                                            phase_d = DATA;
                                            bitno_d = 0;
                                        end else if (prefix_left!=0)
                                            prefix_left_d = prefix_left-1'b1;
                                    end
                                    IDENT: if (bitno==7) begin
                                        pid_d = incoming;
                                        received_pid_d = incoming;
                                        crc_d = incoming[1:0]==1 ? 32'h1f : 32'hffff;
                                        phase_d = DATA;
                                    end
                                    default: begin
                                        crc_d = update_crc;
                                        if (bitno==7) begin
                                            if (left==0 || total==max_body)
                                                problem_d = CAPACITY;
                                            else begin
                                                rx_byte_d = incoming;
                                                rx_write_d = 1;
                                            end
                                        end
                                    end
                                endcase
                            end
                        end
                    end
                end
                SE0: if (usb_zero) begin
                    if (zero_time==149) begin
                        problem_d = BUS_RESET;
                        state_d = WAIT_IDLE;
                    end else zero_time_d = zero_time+1'b1;
                end else begin
                    if (!usb_idle || zero_time<60 || zero_time>100) problem_d = FRAMING;
                    else if (phase==PREFIX && bitno==0) problem_d = KEEPALIVE;
                    cooldown_d = turn;
                    state_d = VALIDATE;
                end
                WAIT_IDLE: if (usb_idle) state_d = VALIDATE;
                VALIDATE: begin
                    state_d = COMPLETE;
                    valid_d = 0;
                    if (problem!=OK) begin
                        result_d = {4'd0,problem};
                        status_d = problem;
                    end else if (phase!=DATA || bitno!=0 || stuffing ||
                                 (usb && (!pid_ok || (token && total!=2))) ||
                                 (ether && total<64) || total<excluded) begin
                        status_d = FRAMING;
                        result_d = {4'd0,FRAMING};
                    end else if (crc_width!=0 && crc!=expected) begin
                        status_d = INTEGRITY;
                        result_d = {4'd0,INTEGRITY};
                    end else begin
                        status_d = OK;
                        result_d = 0;
                        size_d = payload_size;
                        valid_d = 1;
                    end
                end
                default: state_d = IDLE;
            endcase
        end
    end

`ifdef FORMAL
    // Prove that every changed bank has a pulse. The legal RX phases
    // form an inductive invariant, checked both at reset and on each step.
    wire phase_ok = !(state==CHECK || state==SAMPLE || state==ARM_RX) ||
                    phase==PREFIX || phase==IDENT || phase==DATA;
    wire phase_ok_d = !(state_d==CHECK || state_d==SAMPLE || state_d==ARM_RX) ||
                      phase_d==PREFIX || phase_d==IDENT || phase_d==DATA;
    always @* if (reset || phase_ok) begin
        assert(phase_ok_d);
        if (!setup_enable) begin
            assert(op == op_d);
            assert(flag == flag_d);
            assert(arg == arg_d);
            assert(source == source_d);
            assert(resume_pc == resume_pc_d);
            assert(mode == mode_d);
            assert(framed == framed_d);
            assert(msb == msb_d);
            assert(invert_line == invert_line_d);
            assert(sync_enable == sync_enable_d);
            assert(collision_check == collision_check_d);
            assert(run_limit == run_limit_d);
            assert(period == period_d);
            assert(delimiter == delimiter_d);
            assert(turn == turn_d);
            assert(width == width_d);
        end
        if (!bytes_enable) begin
            assert(cursor == cursor_d);
            assert(left == left_d);
            assert(lane == lane_d);
            assert(literal == literal_d);
            assert(pending == pending_d);
            assert(rx_byte == rx_byte_d);
        end
        if (!report_enable) begin
            assert(result == result_d);
            assert(status == status_d);
            assert(size == size_d);
            assert(valid == valid_d);
            assert(received_base == received_base_d);
            assert(received_pid == received_pid_d);
            assert(zero_time == zero_time_d);
            assert(cooldown == cooldown_d);
        end
        if (!symbol_enable) begin
            assert(phase == phase_d);
            assert(prefix_left == prefix_left_d);
            assert(pid == pid_d);
            assert(ones == ones_d);
            assert(shift == shift_d);
            assert(bitno == bitno_d);
            assert(trailer == trailer_d);
            assert(crc == crc_d);
            assert(gaps == gaps_d);
        end
    end
`endif
endmodule
