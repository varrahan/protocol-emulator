// Check the concrete ring against a logical byte sequence by induction.
// All legal initial contents and arbitrary simultaneous pushes and pops.
// A pop accepts the old front, even when the same edge pushes to a full FIFO.
wire [63:0] words;
assign words[7:0] = front;
genvar idx;
generate for (idx=1; idx<8; idx=idx+1) begin: logical
    localparam [2:0] offset = idx-1;
    wire [2:0] a = rd + offset;
    assign words[8*idx+:8] = data[a];
end endgenerate
wire invariant = count <= 8 && wr == rd + (count == 0 ? 3'd0 : count[2:0]-3'd1);
wire legal = (!pop || valid) && (!push || !full || pop);
reg check;
reg [3:0] length;
reg [63:0] expected;
wire [3:0] kept = count - pop;
always @(posedge clk) begin
    check <= clear || (invariant && legal);
    length <= clear ? 0 : kept + push;
    expected <= pop ? words >> 8 : words;
    if (push && kept < 8)
        expected[kept*8+:8] <= din;
end
integer k;
always @* if (check) begin
    assert(invariant);
    assert(count == length);
    assert(valid == (length != 0));
    assert(full == (length == 8));
    for (k=0;k<8;k=k+1)
        if (k < length) assert(words[8*k+:8] == expected[8*k+:8]);
end
