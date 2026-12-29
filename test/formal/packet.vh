// Validation must explicitly commit a good frame. No previous valid
// metadata survives a new receive or failed validation.
always @* begin
    if (state == CHECK && op == RECEIVE && !clear_state)
        assert(!valid_d);
    if (state == VALIDATE && !clear_state) begin
        assert(!owner && !give && report_enable);
        assert(valid_d == (result_d == 0));
        if (problem != OK || phase != DATA || bitno != 0 || stuffing ||
            (ether && total < 64) || total < excluded ||
            (crc_width != 0 && crc != expected))
            assert(!valid_d && result_d != 0);
    end
    if (owner) assert(!sleeping);
    if (clear_state) assert(!launched_d);
end
