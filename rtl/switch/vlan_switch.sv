// The complete switch core: 4 ingress ports, shared buffer, forwarding, 4 egress ports.
module vlan_switch #(
    parameter int NUM_SLOTS    = 32,
    parameter int SLOT_BYTES   = 2048,
    parameter int VLAN_ENTRIES = 4096,
    localparam int PORTS  = switch_pkg::NUM_PORTS,
    localparam int SLOT_W = $clog2(NUM_SLOTS)
) (
    input  logic clk,
    input  logic rst_n,
    output logic init_done,  // frames are ignored until then

    input logic [PORTS-1:0]      rx_valid,
    input logic [PORTS-1:0][7:0] rx_data,
    input logic [PORTS-1:0]      rx_last,

    output logic [PORTS-1:0]      tx_valid,
    output logic [PORTS-1:0][7:0] tx_data,
    output logic [PORTS-1:0]      tx_last,

    // Configuration
    input switch_pkg::port_cfg_t [PORTS-1:0] port_cfg,
    input logic                  [SLOT_W:0]  queue_limit,  // frames per egress queue
    input logic                              vlan_we,
    input logic                  [11:0]      vlan_vid,
    input switch_pkg::vlan_entry_t           vlan_entry,

    // Events, one cycle per frame
    output logic                     [PORTS-1:0] drop_length,
    output logic                     [PORTS-1:0] drop_fcs,
    output logic                     [PORTS-1:0] drop_no_buffer,
    output logic                                 drop_fwd,
    output logic                     [1:0]       drop_fwd_port,
    output switch_pkg::drop_reason_t             drop_fwd_reason,
    output logic                     [PORTS-1:0] drop_queue_full,

    output logic [SLOT_W:0] free_slots
);

  // Untagged frame including FCS; it must also fit in a slot
  localparam int MAX_FRAME = SLOT_BYTES < 1518 ? SLOT_BYTES : 1518;

  logic [PORTS-1:0] reserved, take, done;
  logic [PORTS-1:0][SLOT_W-1:0] reserved_slot, done_slot;

  logic [PORTS-1:0] wr_valid, wr_end, rd_start, rd_valid, rd_en;
  logic [PORTS-1:0][7:0] wr_data, rd_data;
  logic [PORTS-1:0][SLOT_W-1:0] rd_slot;

  logic [PORTS-1:0] req_valid, req_ready;
  logic [PORTS-1:0][SLOT_W-1:0] req_slot;
  switch_pkg::frame_info_t [PORTS-1:0] req_info;

  logic [11:0] lookup_vid;
  switch_pkg::vlan_entry_t lookup_entry;

  logic commit;
  logic [SLOT_W-1:0] commit_slot;
  logic [PORTS-1:0] commit_ports, commit_untagged, queue_full;
  logic [10:0] commit_len;
  logic [15:0] commit_tci;

  for (genvar p = 0; p < PORTS; p++) begin : g_port
    ingress_port #(
        .SLOT_W   (SLOT_W),
        .MAX_FRAME(MAX_FRAME)
    ) u_ingress (
        .clk           (clk),
        .rst_n         (rst_n),
        .enable        (port_cfg[p].enable && init_done),
        .rx_valid      (rx_valid[p]),
        .rx_data       (rx_data[p]),
        .rx_last       (rx_last[p]),
        .reserved      (reserved[p]),
        .reserved_slot (reserved_slot[p]),
        .take          (take[p]),
        .wr_valid      (wr_valid[p]),
        .wr_data       (wr_data[p]),
        .wr_end        (wr_end[p]),
        .req_valid     (req_valid[p]),
        .req_ready     (req_ready[p]),
        .req_slot      (req_slot[p]),
        .req_info      (req_info[p]),
        .drop_length   (drop_length[p]),
        .drop_fcs      (drop_fcs[p]),
        .drop_no_buffer(drop_no_buffer[p])
    );

    switch_pkg::frame_desc_t push_desc, queue_desc;
    logic queue_valid, queue_pop;
    logic [SLOT_W-1:0] queue_slot;
    logic [SLOT_W:0] queue_count;

    assign push_desc.len     = commit_len;
    assign push_desc.add_tag = !commit_untagged[p];
    assign push_desc.tci     = commit_tci;
    assign queue_full[p]     = queue_count >= queue_limit;

    // A queue can hold every slot, so it never overflows
    fifo #(
        .WIDTH(SLOT_W + $bits(push_desc)),
        .DEPTH(NUM_SLOTS)
    ) u_queue (
        .clk  (clk),
        .rst_n(rst_n),
        .push (commit && commit_ports[p]),
        .wdata({commit_slot, push_desc}),
        .valid(queue_valid),
        .rdata({queue_slot, queue_desc}),
        .pop  (queue_pop),
        .count(queue_count)
    );

    egress_port #(
        .SLOT_W(SLOT_W)
    ) u_egress (
        .clk        (clk),
        .rst_n      (rst_n),
        .queue_valid(queue_valid),
        .queue_slot (queue_slot),
        .queue_desc (queue_desc),
        .queue_pop  (queue_pop),
        .rd_start   (rd_start[p]),
        .rd_slot    (rd_slot[p]),
        .rd_valid   (rd_valid[p]),
        .rd_data    (rd_data[p]),
        .rd_en      (rd_en[p]),
        .done       (done[p]),
        .done_slot  (done_slot[p]),
        .tx_valid   (tx_valid[p]),
        .tx_data    (tx_data[p]),
        .tx_last    (tx_last[p])
    );
  end

  slot_manager #(
      .NUM_SLOTS(NUM_SLOTS)
  ) u_slots (
      .clk          (clk),
      .rst_n        (rst_n),
      .reserved     (reserved),
      .reserved_slot(reserved_slot),
      .take         (take),
      .commit       (commit),
      .commit_slot  (commit_slot),
      .commit_ports (commit_ports),
      .done         (done),
      .done_slot    (done_slot),
      .free_slots   (free_slots)
  );

  packet_buffer #(
      .NUM_SLOTS (NUM_SLOTS),
      .SLOT_BYTES(SLOT_BYTES)
  ) u_buffer (
      .clk     (clk),
      .rst_n   (rst_n),
      .wr_valid(wr_valid),
      .wr_data (wr_data),
      .wr_slot (reserved_slot),
      .wr_end  (wr_end),
      .rd_start(rd_start),
      .rd_slot (rd_slot),
      .rd_valid(rd_valid),
      .rd_data (rd_data),
      .rd_en   (rd_en)
  );

  vlan_table #(
      .ENTRIES(VLAN_ENTRIES)
  ) u_vlans (
      .clk      (clk),
      .rst_n    (rst_n),
      .init_done(init_done),
      .cfg_we   (vlan_we),
      .cfg_vid  (vlan_vid),
      .cfg_entry(vlan_entry),
      .vid      (lookup_vid),
      .entry    (lookup_entry)
  );

  forwarding #(
      .SLOT_W(SLOT_W)
  ) u_forwarding (
      .clk            (clk),
      .rst_n          (rst_n),
      .port_cfg       (port_cfg),
      .req_valid      (req_valid),
      .req_ready      (req_ready),
      .req_slot       (req_slot),
      .req_info       (req_info),
      .vlan_vid       (lookup_vid),
      .vlan_entry     (lookup_entry),
      .queue_full     (queue_full),
      .commit         (commit),
      .commit_slot    (commit_slot),
      .commit_ports   (commit_ports),
      .commit_len     (commit_len),
      .commit_tci     (commit_tci),
      .commit_untagged(commit_untagged),
      .drop           (drop_fwd),
      .drop_port      (drop_fwd_port),
      .drop_reason    (drop_fwd_reason),
      .drop_queue_full(drop_queue_full)
  );

endmodule
