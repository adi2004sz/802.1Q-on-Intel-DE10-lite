// One ingress port: parses frames, stores them in the reserved slot and
// asks the forwarding engine what to do with the valid ones.
module ingress_port #(
    parameter int SLOT_W    = 5,
    parameter int MAX_FRAME = 1518
) (
    input logic clk,
    input logic rst_n,
    input logic enable,

    input logic       rx_valid,
    input logic [7:0] rx_data,
    input logic       rx_last,

    input  logic              reserved,
    input  logic [SLOT_W-1:0] reserved_slot,
    output logic              take,

    output logic       wr_valid,
    output logic [7:0] wr_data,
    output logic       wr_end,

    output logic                    req_valid,
    input  logic                    req_ready,
    output logic [SLOT_W-1:0]       req_slot,
    output switch_pkg::frame_info_t req_info,

    output logic drop_length,
    output logic drop_fcs,
    output logic drop_no_buffer
);

  logic in_frame;
  logic accept;    // the port was enabled when this frame started
  logic has_slot;  // a slot was reserved when this frame started

  logic parsed_valid, info_valid;
  switch_pkg::frame_info_t info;

  wire first = rx_valid && !in_frame;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      in_frame <= 1'b0;
      accept   <= 1'b0;
      has_slot <= 1'b0;
    end else begin
      if (rx_valid) in_frame <= !rx_last;
      if (first) begin
        accept   <= enable;
        has_slot <= reserved;
      end
    end
  end

  ingress_parser #(
      .MAX_FRAME(MAX_FRAME)
  ) u_parser (
      .clk        (clk),
      .rst_n      (rst_n),
      .rx_valid   (rx_valid && (first ? enable : accept)),
      .rx_data    (rx_data),
      .rx_last    (rx_last),
      .wr_valid   (parsed_valid),
      .wr_data    (wr_data),
      .info_valid (info_valid),
      .info       (info),
      .drop_length(drop_length),
      .drop_fcs   (drop_fcs)
  );

  assign wr_valid       = parsed_valid && has_slot;
  assign wr_end         = info_valid || drop_length || drop_fcs;
  assign take           = info_valid && has_slot;
  assign drop_no_buffer = info_valid && !has_slot;

  // The request is stored, because the next frame can start before it is served
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) req_valid <= 1'b0;
    else if (take) req_valid <= 1'b1;
    else if (req_ready) req_valid <= 1'b0;
  end

  always_ff @(posedge clk) begin
    if (take) begin
      req_info <= info;
      req_slot <= reserved_slot;
    end
  end

endmodule
