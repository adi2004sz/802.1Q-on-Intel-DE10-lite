// Tracks which buffer slots are in use.
//
// Every ingress port keeps one slot reserved, ready for its next frame. After taking it,
// the port gets a new one within 4 cycles if any slot is free. A frame that ingress drops
// does not take the slot, so there is nothing to give back.
//
// commit sets the destinations of a taken slot. The slot is released when every
// destination port has reported done, or at once if there are no destinations.
module slot_manager #(
    parameter int NUM_SLOTS = 32,
    localparam int PORTS  = switch_pkg::NUM_PORTS,
    localparam int SLOT_W = $clog2(NUM_SLOTS)
) (
    input logic clk,
    input logic rst_n,

    output logic [PORTS-1:0]             reserved,
    output logic [PORTS-1:0][SLOT_W-1:0] reserved_slot,
    input  logic [PORTS-1:0]             take,

    input logic              commit,
    input logic [SLOT_W-1:0] commit_slot,
    input logic [ PORTS-1:0] commit_ports,

    input logic [PORTS-1:0]             done,
    input logic [PORTS-1:0][SLOT_W-1:0] done_slot,

    output logic [SLOT_W:0] free_slots
);

  logic [NUM_SLOTS-1:0] busy;
  logic [NUM_SLOTS-1:0][PORTS-1:0] pending, still_pending;

  logic [1:0] turn;
  logic [SLOT_W-1:0] free_slot;

  wire give = !reserved[turn] && busy != '1;

  always_comb begin
    free_slot  = '0;
    free_slots = '0;
    for (int s = NUM_SLOTS - 1; s >= 0; s--) begin
      if (!busy[s]) begin
        free_slot  = SLOT_W'(s);
        free_slots = free_slots + 1'b1;
      end
    end
  end

  always_comb begin
    still_pending = pending;
    for (int p = 0; p < PORTS; p++) if (done[p]) still_pending[done_slot[p]][p] = 1'b0;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      turn     <= '0;
      busy     <= '0;
      pending  <= '0;
      reserved <= '0;
    end else begin
      turn     <= turn + 1'b1;
      pending  <= still_pending;
      reserved <= reserved & ~take;

      for (int s = 0; s < NUM_SLOTS; s++)
        if (pending[s] != '0 && still_pending[s] == '0) busy[s] <= 1'b0;

      if (commit) begin
        pending[commit_slot] <= commit_ports;
        if (commit_ports == '0) busy[commit_slot] <= 1'b0;
      end

      if (give) begin
        reserved[turn]  <= 1'b1;
        busy[free_slot] <= 1'b1;
      end
    end
  end

  always_ff @(posedge clk) if (give) reserved_slot[turn] <= free_slot;

endmodule
