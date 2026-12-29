// Test only: ingress -> one-frame memory -> egress.
module port_loopback (
    input logic clk,
    input logic rst_n,

    input logic       rx_valid,
    input logic [7:0] rx_data,
    input logic       rx_last,

    input logic        tag_out,
    input logic [15:0] pvid_tci,  // tag used for frames that arrive untagged

    output logic       tx_valid,
    output logic [7:0] tx_data,
    output logic       tx_last,

    output logic drop_length,
    output logic drop_fcs
);

  switch_pkg::frame_info_t info;
  logic info_valid, wr_valid, rd_en, ready;
  logic [7:0] wr_data;

  logic [7:0] mem[2048];
  logic [10:0] wr_ptr, rd_ptr;

  always_ff @(posedge clk) begin
    if (wr_valid) mem[wr_ptr] <= wr_data;
    if (!rst_n || (rx_valid && rx_last)) wr_ptr <= '0;
    else if (wr_valid) wr_ptr <= wr_ptr + 1'b1;
    if (!rst_n || info_valid) rd_ptr <= '0;
    else if (rd_en) rd_ptr <= rd_ptr + 1'b1;
  end

  always_ff @(posedge clk) assert (!(info_valid && !ready));

  ingress_parser u_ingress (.*);

  egress_framer u_egress (
      .start  (info_valid),
      .len    (info.len),
      .add_tag(tag_out),
      .tci    (info.has_tag ? {info.pcp, info.dei, info.vid} : pvid_tci),
      .rd_data(mem[rd_ptr]),
      .*
  );

endmodule
