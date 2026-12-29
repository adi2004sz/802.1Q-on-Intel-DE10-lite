// One egress port: takes frames from its queue, reads them from the buffer and sends them.
module egress_port #(
    parameter int SLOT_W = 5
) (
    input logic clk,
    input logic rst_n,

    input  logic                    queue_valid,
    input  logic [SLOT_W-1:0]       queue_slot,
    input  switch_pkg::frame_desc_t queue_desc,
    output logic                    queue_pop,

    output logic              rd_start,
    output logic [SLOT_W-1:0] rd_slot,
    input  logic              rd_valid,
    input  logic [       7:0] rd_data,
    output logic              rd_en,

    output logic              done,
    output logic [SLOT_W-1:0] done_slot,

    output logic       tx_valid,
    output logic [7:0] tx_data,
    output logic       tx_last
);

  typedef enum logic [1:0] {
    IDLE,
    LOAD,  // waiting for the first bytes and for the gap to end
    SEND
  } state_t;

  state_t state;
  logic ready;
  logic [SLOT_W-1:0] slot;
  switch_pkg::frame_desc_t desc;

  wire start = state == LOAD && rd_valid;

  assign queue_pop = state == IDLE && queue_valid;
  assign rd_start  = queue_pop;
  assign rd_slot   = queue_slot;
  assign done      = tx_last;
  assign done_slot = slot;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) state <= IDLE;
    else
      case (state)
        IDLE:    if (queue_valid) state <= LOAD;
        LOAD:    if (start && ready) state <= SEND;
        default: if (tx_last) state <= IDLE;
      endcase
  end

  always_ff @(posedge clk) begin
    if (queue_pop) begin
      slot <= queue_slot;
      desc <= queue_desc;
    end
  end

  egress_framer u_framer (
      .clk     (clk),
      .rst_n   (rst_n),
      .start   (start),
      .ready   (ready),
      .len     (desc.len),
      .add_tag (desc.add_tag),
      .tci     (desc.tci),
      .rd_en   (rd_en),
      .rd_data (rd_data),
      .tx_valid(tx_valid),
      .tx_data (tx_data),
      .tx_last (tx_last)
  );

endmodule
