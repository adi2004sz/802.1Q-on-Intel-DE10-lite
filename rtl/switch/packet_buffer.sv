// Shared frame memory. Each port owns every fourth cycle, for both writing and reading,
// so all ports run at full rate without an arbiter.
module packet_buffer #(
    parameter int NUM_SLOTS  = 32,
    parameter int SLOT_BYTES = 2048,
    localparam int PORTS  = switch_pkg::NUM_PORTS,
    localparam int SLOT_W = $clog2(NUM_SLOTS)
) (
    input logic clk,
    input logic rst_n,

    input logic [PORTS-1:0]             wr_valid,
    input logic [PORTS-1:0][       7:0] wr_data,
    input logic [PORTS-1:0][SLOT_W-1:0] wr_slot,
    input logic [PORTS-1:0]             wr_end,

    input  logic [PORTS-1:0]             rd_start,
    input  logic [PORTS-1:0][SLOT_W-1:0] rd_slot,
    output logic [PORTS-1:0]             rd_valid,
    output logic [PORTS-1:0][       7:0] rd_data,
    input  logic [PORTS-1:0]             rd_en
);

  localparam int WORD_W = $clog2(SLOT_BYTES) - 2;
  localparam int ADDR_W = SLOT_W + WORD_W;

  logic [1:0] phase;

  logic [PORTS-1:0] we;
  logic [PORTS-1:0][ADDR_W-1:0] waddr, raddr;
  logic [PORTS-1:0][31:0] wdata;
  logic [31:0] rdata;

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) phase <= '0;
    else phase <= phase + 1'b1;

  for (genvar p = 0; p < PORTS; p++) begin : g_port
    buffer_writer #(
        .SLOT_W(SLOT_W),
        .WORD_W(WORD_W)
    ) u_writer (
        .clk     (clk),
        .rst_n   (rst_n),
        .wr_valid(wr_valid[p]),
        .wr_data (wr_data[p]),
        .wr_slot (wr_slot[p]),
        .wr_end  (wr_end[p]),
        .turn    (phase == 2'(p)),
        .mem_we  (we[p]),
        .mem_addr(waddr[p]),
        .mem_data(wdata[p])
    );

    buffer_reader #(
        .SLOT_W(SLOT_W),
        .WORD_W(WORD_W)
    ) u_reader (
        .clk     (clk),
        .rst_n   (rst_n),
        .start   (rd_start[p]),
        .slot    (rd_slot[p]),
        .rd_valid(rd_valid[p]),
        .rd_data (rd_data[p]),
        .rd_en   (rd_en[p]),
        .turn    (phase == 2'(p)),
        .mem_addr(raddr[p]),
        .mem_data(rdata)
    );
  end

  ram_1r1w #(
      .WIDTH(32),
      .DEPTH(NUM_SLOTS * SLOT_BYTES / 4)
  ) u_mem (
      .clk  (clk),
      .we   (we[phase]),
      .waddr(waddr[phase]),
      .wdata(wdata[phase]),
      .raddr(raddr[phase]),
      .rdata(rdata)
  );

endmodule
