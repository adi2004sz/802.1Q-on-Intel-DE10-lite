// Port membership of every VLAN, indexed by VID. The entry is valid one cycle after vid.
// The table is cleared after reset; writes are accepted once init_done is high.
module vlan_table #(
    parameter int ENTRIES = 4096  // VIDs from ENTRIES up have no members
) (
    input  logic clk,
    input  logic rst_n,
    output logic init_done,

    input logic                    cfg_we,
    input logic [11:0]             cfg_vid,
    input switch_pkg::vlan_entry_t cfg_entry,

    input  logic [11:0]             vid,
    output switch_pkg::vlan_entry_t entry
);

  localparam int ADDR_W = $clog2(ENTRIES);

  logic [ADDR_W-1:0] init_addr;
  logic in_range;
  switch_pkg::vlan_entry_t stored;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      init_addr <= '0;
      init_done <= 1'b0;
    end else if (!init_done) begin
      init_addr <= init_addr + 1'b1;
      init_done <= init_addr == '1;
    end
  end

  always_ff @(posedge clk) in_range <= 13'(vid) < 13'(ENTRIES);

  assign entry = in_range ? stored : '0;

  ram_1r1w #(
      .WIDTH($bits(stored)),
      .DEPTH(ENTRIES)
  ) u_mem (
      .clk  (clk),
      .we   (!init_done || (cfg_we && 13'(cfg_vid) < 13'(ENTRIES))),
      .waddr(init_done ? cfg_vid[ADDR_W-1:0] : init_addr),
      .wdata(init_done ? cfg_entry : '0),
      .raddr(vid[ADDR_W-1:0]),
      .rdata(stored)
  );

endmodule
