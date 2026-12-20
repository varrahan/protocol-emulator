// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Local phase sequencer. The descriptor stays on SRAM DOUT until finish.
// All clocks, including an external SCK, are observed as data on clk.
module serial_transfer (
    input wire clk, config_clk, cancel, issue, tx_bit,
    input wire [3:0] pins, prev,
    input wire [55:13] fields,
    input wire [7:0] flags,
    output reg busy,
    output wire finish, malformed, send_bit, sample_bit, shift_tx,
    output wire clock_update, clock_value, clock_enable
);
    localparam [2:0] TIMED=0, EXTERNAL=1, STRETCH=2, PULSE=4, LEVEL=6;
    wire [2:0] mode = flags[3:1];
    wire [1:0] ck = fields[20:19];
    wire [1:0] output_pin = fields[18:17];
    wire [1:0] input_pin = fields[16:15];
    wire idle = fields[14];
    wire phase = fields[13];
    wire external_clock = mode == EXTERNAL;
    wire stretch = mode == STRETCH;
    wire pulse = mode == PULSE;
    wire level_wait = mode == LEVEL;
    wire select_cs = mode == TIMED && fields[55];
    wire [1:0] cs = fields[54:53];
    wire clock_pin = flags[6] || external_clock || stretch || pulse;
    wire tx_en = flags[5];
    wire rx_en = flags[4];
    wire [3:0] offset = fields[51:48];
    // Validate fields that could cause contention, a missing edge or a
    // sample beyond the end of the transfer before driving any new outputs.
    assign malformed =
        (clock_pin && tx_en && ck == output_pin) ||
        (select_cs && ((clock_pin && cs == ck) || (tx_en && cs == output_pin))) ||
        (mode == TIMED && (offset != 0 && (!rx_en || phase || {8'b0,offset} > fields[35:24]))) ||
        (external_clock && (flags[6] || (fields[52] && (phase || !rx_en)))) ||
        (stretch && (idle || !phase || !flags[6] || (tx_en && !flags[0]))) ||
        (pulse && (tx_en || rx_en || !flags[6] ||
                   fields[47:36] >= fields[35:24] || {4'b0,fields[55:48]} >= fields[35:24])) ||
        (level_wait && |flags[6:4]) || mode == 7;

    reg [11:0] elapsed, first_end, second_end;
    reg [2:0] index;
    reg second;
    reg [3:0] pending;
    reg stretched_tx;
    wire observed = pins[ck];
    wire edge_seen = prev[ck] != observed && observed == (second ? idle : !idle);
    wire blocked = (stretch && second && !observed) || (level_wait && observed != idle);
    wire [11:0] first_limit = pulse && tx_bit ? {4'b0,fields[55:48]} : first_end;
    wire time_up = elapsed == (second ? second_end : first_limit);
    wire advance = busy && (external_clock ? edge_seen : (time_up && !blocked));
    wire final_bit = index == fields[23:21];
    wire finish_early = external_clock && fields[52];
    assign finish = advance && (level_wait || (final_bit && (second || finish_early)));

    // CPHA=0 launches at issue. CPHA=1 launches on the first active edge.
    // In bus-wait mode change SDA one clock after driving SCL low.
    assign send_bit = tx_en && (stretch ? (issue || stretched_tx) :
        ((issue && !phase) || (advance && second != phase && !finish)));
    assign shift_tx = send_bit || (pulse && advance && second);
    wire sample_now = advance && rx_en && second == phase;
    wire delayed = mode == TIMED && offset != 0;
    assign sample_bit = (sample_now && !delayed) || (busy && pending == 1);
    assign clock_update = flags[6] && (issue || advance);
    assign clock_value = pulse ? (issue || (second && !finish)) :
                         (stretch ? 1'b0 : (issue || second ? idle : !idle));
    assign clock_enable = !stretch || issue || second;

    always @(posedge clk) begin
        if (cancel || finish) begin
            busy <= 0;
            second <= 0;
            index <= 0;
            elapsed <= 0;
            pending <= 0;
            stretched_tx <= 0;
        end else if (issue) begin
            busy <= 1;
            second <= 0;
            index <= 0;
            elapsed <= 0;
            pending <= 0;
            stretched_tx <= 0;
        end else if (busy) begin
            stretched_tx <= stretch && advance && second;
            if (sample_now && delayed)
                pending <= offset;
            else if (pending != 0)
                pending <= pending - 4'd1;
            if (advance) begin
                second <= !second;
                if (second)
                    index <= index + 3'd1;
            end
            if (blocked || (advance && (!pulse || second)))
                elapsed <= 0;
            else if (!external_clock)
                elapsed <= elapsed + 12'd1;
        end
    end

    // The phase limits are consumed only after issue.
    always @(posedge config_clk) begin
        if (issue) begin
            first_end <= fields[47:36];
            second_end <= fields[35:24];
        end
    end
    wire _unused = &{1'b0, flags[7], input_pin};
endmodule
