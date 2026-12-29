// Reads one slot for an egress port and presents it byte by byte.
//
// Each port reads one 32-bit word every 4 cycles, exactly its line rate. Four words
// are fetched ahead, so once rd_valid is high the bytes can be consumed without pauses.
// The reader does not know the frame length: it fetches until the next start.
module buffer_reader #(
    parameter int SLOT_W = 5,
    parameter int WORD_W = 9
) (
    input logic clk,
    input logic rst_n,

    input logic              start,
    input logic [SLOT_W-1:0] slot,

    output logic       rd_valid,
    output logic [7:0] rd_data,
    input  logic       rd_en,

    input  logic                     turn,  // this port may read in this cycle
    output logic [SLOT_W+WORD_W-1:0] mem_addr,
    input  logic [             31:0] mem_data
);

  logic [31:0] words    [4];
  logic [ 1:0] wr_word;
  logic [ 3:0] rd_byte;  // {word, byte}
  logic [ 2:0] count;    // words available

  logic active, arriving;

  wire fetch = active && turn && count < 3'd4;  // the previous word has always arrived by now
  wire pop = rd_en && rd_byte[1:0] == 2'd3;

  assign rd_valid = count != 3'd0;
  assign rd_data  = words[rd_byte[3:2]][{~rd_byte[1:0], 3'b000}+:8];

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      active   <= 1'b0;
      arriving <= 1'b0;
      count    <= '0;
      wr_word  <= '0;
      rd_byte  <= '0;
    end else if (start) begin
      active   <= 1'b1;
      arriving <= 1'b0;
      count    <= '0;
      wr_word  <= '0;
      rd_byte  <= '0;
    end else begin
      arriving <= fetch;
      count    <= count + 3'(arriving) - 3'(pop);
      if (arriving) wr_word <= wr_word + 1'b1;
      if (rd_en) rd_byte <= rd_byte + 1'b1;
    end
  end

  always_ff @(posedge clk) begin
    if (arriving) words[wr_word] <= mem_data;
    if (start) mem_addr <= {slot, WORD_W'(0)};
    else if (fetch) mem_addr[WORD_W-1:0] <= mem_addr[WORD_W-1:0] + 1'b1;
  end

endmodule
