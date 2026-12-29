always @* begin
    if (reset || clear || stop || !(&running)) assert(!move01 && !move10);
    if (move01) assert(routes[0] && rx_valid[0] && !tx_full[1]);
    if (move10) assert(routes[1] && rx_valid[1] && !tx_full[0]);
    if (active) begin
        assert(move01 == (routes[0] && rx_valid[0] && !tx_full[1]));
        assert(move10 == (routes[1] && rx_valid[1] && !tx_full[0]));
    end
    if ((|running) && (|((pin_prev ^ pin_sync) & required))) assert(need_core);
end
