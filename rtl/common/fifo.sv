// FIFO on top of ram_1r1w. rdata shows the oldest entry while valid is high.
// The caller must not push when count == DEPTH.
module fifo #(
    parameter int WIDTH = 32,
    parameter int DEPTH = 32   // power of two
) (
    input logic clk,
    input logic rst_n,

    input logic             push,
    input logic [WIDTH-1:0] wdata,

    output logic             valid,
    output logic [WIDTH-1:0] rdata,
    input  logic             pop,

    output logic [$clog2(DEPTH):0] count
);

  localparam int PTR_W = $clog2(DEPTH);

  logic [PTR_W-1:0] wr_ptr, rd_ptr;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      wr_ptr <= '0;
      rd_ptr <= '0;
      count  <= '0;
      valid  <= 1'b0;
    end else begin
      if (push) wr_ptr <= wr_ptr + 1'b1;
      if (pop) rd_ptr <= rd_ptr + 1'b1;
      count <= count + (PTR_W + 1)'(push) - (PTR_W + 1)'(pop);
      valid <= count != '0 && !pop;  // the memory needs one cycle to follow rd_ptr
    end
  end

  ram_1r1w #(
      .WIDTH(WIDTH),
      .DEPTH(DEPTH)
  ) u_mem (
      .clk  (clk),
      .we   (push),
      .waddr(wr_ptr),
      .wdata(wdata),
      .raddr(rd_ptr),
      .rdata(rdata)
  );

endmodule
