// The intent of an interrupted row can never reach SRAM or the ALU.
// Treat RAM contents, FIFO availability and transfer inputs as arbitrary.
wire live = running && !initialize && pc <= last;
wire expired = live && remaining == 1;
reg interrupted, failed, counting_down, arming;
reg [7:0] destination;
reg [15:0] deadline;
always @(posedge clk) begin
    interrupted <= live && (pin_event || remaining == 1) && handler <= last;
    destination <= pin_event ? abort_pc : timeout_pc;
    // A malformed descriptor or invalid branch faults at issue. A parked
    // descriptor cannot turn malformed mid-transfer (SRAM holds the row).
    // Allow interrupts at every phase, and packet errors at completion.
    failed <= live && invalid && (preempt ||
        ((!packet_busy || packet_done) && (!transfer || !busy)));
    counting_down <= live && remaining > 1 && !cancel && !watch;
    arming <= live && watch && !cancel;
    deadline <= watch ? rule[47:32] : remaining - 1'b1;
end
always @* begin
    if (expired || (live && pin_event)) begin
        assert(!commit && !access_packet && cancel_packet && exec_enable);
        assert(successor == (pin_event ? abort_pc : timeout_pc));
    end
    if (interrupted) begin
        assert(pc == destination && running);
        assert(local_oe == 0 && local_drive == 0 && remaining == 0);
    end
    if (failed) assert(fault && !running && local_oe == 0);
    if (counting_down || arming) assert(remaining == deadline);
    if (route_pop || route_push) assert(exec_enable && !wait_ok);
end

// An arbitrary change outside both history masks preserves the decision
// on a stationary wait. Assume a stable sampled pair when entering sleep.
(* anyconst *) reg [3:0] alternative;
wire [7:0] samples = {prev, alternative};
wire other_hit = ((((samples ^ arg[7:0]) & arg[15:8]) == 0) ^ invert);
always @* if (live && wait_ok && !request) begin
    assert(!exec_enable && !read_word && !commit && !timing_enable);
    if (((alternative ^ pins) & required) == 0) begin
        if (key == 1) assert(!other_hit);
        assert(!(|abort_mask) || |((samples ^ abort_value) & abort_mask));
    end
    // On a gated edge the reference would advance history to pins.
    if (((prev ^ pins) & required) == 0) begin
        assert((((prev ^ pins) & abort_mask[7:4]) == 0));
        if (key == 1) assert(((prev ^ pins) & arg[15:12]) == 0);
    end
end
