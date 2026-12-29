// Ethernet CRC-32, one byte per cycle.
// The FCS is ~crc, sent least significant byte first.
module crc32 (
    input  logic        clk,
    input  logic        en,
    input  logic        first,  // start a new frame with this byte
    input  logic [ 7:0] data,
    output logic [31:0] crc
);

  localparam logic [31:0] POLY = 32'hEDB88320;  // 0x04C11DB7, bit-reversed

  logic [31:0] next;

  always_comb begin
    next = (first ? 32'hFFFFFFFF : crc) ^ {24'b0, data};
    for (int i = 0; i < 8; i++) next = (next >> 1) ^ (next[0] ? POLY : 32'b0);
  end

  always_ff @(posedge clk) if (en) crc <= next;

endmodule
