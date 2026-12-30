// Decides where each frame goes. Serves one frame at a time, taking the ports in turn.
module forwarding #(
    parameter int SLOT_W = 5,
    localparam int PORTS = switch_pkg::NUM_PORTS
) (
    input logic clk,
    input logic rst_n,

    input switch_pkg::port_cfg_t [PORTS-1:0] port_cfg,

    input  logic                    [PORTS-1:0]             req_valid,
    output logic                    [PORTS-1:0]             req_ready,
    input  logic                    [PORTS-1:0][SLOT_W-1:0] req_slot,
    input  switch_pkg::frame_info_t [PORTS-1:0]             req_info,

    output logic [11:0]             vlan_vid,
    input  switch_pkg::vlan_entry_t vlan_entry,

    // Result: one commit per frame, with no ports if the frame is dropped
    input  logic [ PORTS-1:0]       queue_full,
    output logic                    commit,
    output logic [SLOT_W-1:0]       commit_slot,
    output logic [ PORTS-1:0]       commit_ports,
    output logic [      10:0]       commit_len,
    output logic [      15:0]       commit_tci,
    output logic [ PORTS-1:0]       commit_untagged,

    output logic                                 drop,
    output logic                     [1:0]       drop_port,
    output switch_pkg::drop_reason_t             drop_reason,
    output logic                     [PORTS-1:0] drop_queue_full
);

  typedef enum logic [1:0] {
    IDLE,
    LOOKUP,
    DECIDE
  } state_t;

  state_t state;
  logic [1:0] src;
  logic [SLOT_W-1:0] slot;
  switch_pkg::frame_info_t info;

  // ---- Sequencing ----
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= IDLE;
      src   <= '0;
    end else begin
      case (state)
        IDLE:
        if (req_valid[src]) state <= LOOKUP;
        else src <= src + 1'b1;
        LOOKUP: state <= DECIDE;
        default: begin
          state <= IDLE;
          src   <= src + 1'b1;
        end
      endcase
    end
  end

  always_comb begin
    req_ready      = '0;
    req_ready[src] = state == IDLE;
  end

  always_ff @(posedge clk) begin
    if (state == IDLE) begin
      info <= req_info[src];
      slot <= req_slot[src];
    end
  end

  // ---- Classification ----
  switch_pkg::port_cfg_t cfg;
  assign cfg = port_cfg[src];

  wire vlan_tagged = info.has_tag && info.vid != '0;
  wire [11:0] vid = vlan_tagged ? info.vid : cfg.pvid;
  wire [2:0] pcp = info.has_tag ? info.pcp : cfg.pcp;

  assign vlan_vid = vid;

  wire unused = &{1'b0, cfg.enable, info.src_mac};  // MAC learning is milestone 4

  // ---- Decision ----
  logic [PORTS-1:0] enabled, dest;
  logic type_ok;

  always_comb begin
    for (int p = 0; p < PORTS; p++) enabled[p] = port_cfg[p].enable;

    dest      = vlan_entry.members & enabled;
    dest[src] = 1'b0;

    case (cfg.accept)
      switch_pkg::ACCEPT_TAGGED:   type_ok = vlan_tagged;
      switch_pkg::ACCEPT_UNTAGGED: type_ok = !vlan_tagged;
      default:                     type_ok = 1'b1;
    endcase
  end

  always_comb begin
    drop        = state == DECIDE;
    drop_reason = switch_pkg::DROP_NO_DEST;
    // 01:80:C2:00:00:00 to 0F: spanning tree, LACP and other link-local protocols
    if (info.dst_mac[47:4] == 44'h0180C200000) drop_reason = switch_pkg::DROP_RESERVED_DA;
    else if (!type_ok) drop_reason = switch_pkg::DROP_FRAME_TYPE;
    else if (vid == '1 || !vlan_entry.members[src]) drop_reason = switch_pkg::DROP_VLAN;
    else if (dest != '0) drop = 1'b0;
  end

  wire forward = state == DECIDE && !drop;

  assign drop_port       = src;
  assign drop_queue_full = forward ? dest & queue_full : '0;

  assign commit          = state == DECIDE;
  assign commit_slot     = slot;
  assign commit_ports    = forward ? dest & ~queue_full : '0;
  assign commit_len      = info.len;
  assign commit_tci      = {pcp, info.dei, vid};
  assign commit_untagged = vlan_entry.untagged;

endmodule
