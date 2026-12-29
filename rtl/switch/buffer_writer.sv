// Packs the bytes of one ingress port into 32-bit words, first byte in the top bits.
//
// wr_end pulses after the last byte. A partial last word is then completed with
// filler bytes, which takes up to 3 cycles.
module buffer_writer #(
    parameter int SLOT_W = 5,
    parameter int WORD_W = 9
) (
    input logic clk,
    input logic rst_n,

    input logic              wr_valid,
    input logic [       7:0] wr_data,
    input logic [SLOT_W-1:0] wr_slot,   // sampled with the first byte
    input logic              wr_end,

    input  logic                     turn,  // this port may write in this cycle
    output logic                     mem_we,
    output logic [SLOT_W+WORD_W-1:0] mem_addr,
    output logic [             31:0] mem_data
);

  logic [WORD_W+1:0] pos;  // byte index in the slot
  logic [SLOT_W-1:0] slot;
  logic [      23:0] bytes;
  logic              flush;
  logic              full;  // mem_data waits for its turn

  wire push = wr_valid || (flush && pos[1:0] != 2'd0);
  wire word_done = push && pos[1:0] == 2'd3;

  assign mem_we = full && turn;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pos   <= '0;
      flush <= 1'b0;
      full  <= 1'b0;
    end else begin
      if (push) pos <= pos + 1'b1;

      if (wr_end) flush <= 1'b1;
      else if (flush && pos[1:0] == 2'd0) begin
        flush <= 1'b0;
        pos   <= '0;
      end

      if (word_done) full <= 1'b1;
      else if (turn) full <= 1'b0;
    end
  end

  always_ff @(posedge clk) begin
    if (wr_valid && pos == '0) slot <= wr_slot;
    if (push) bytes <= {bytes[15:0], wr_data};
    if (word_done) begin
      mem_data <= {bytes, wr_data};
      mem_addr <= {slot, pos[WORD_W+1:2]};
    end
  end

endmodule
