// Extracts the header, removes the 802.1Q tag and the FCS, checks FCS and length.
//
// One cycle after rx_last, exactly one of info_valid, drop_length or drop_fcs
// is high. info then stays stable until the next frame starts.
module ingress_parser #(
    parameter int MAX_FRAME = 1518  // untagged, including FCS
) (
    input logic clk,
    input logic rst_n,

    input logic       rx_valid,
    input logic [7:0] rx_data,
    input logic       rx_last,

    output logic       wr_valid,
    output logic [7:0] wr_data,

    output logic                    info_valid,
    output switch_pkg::frame_info_t info,
    output logic                    drop_length,
    output logic                    drop_fcs
);

  // CRC register value after a good frame, FCS included
  localparam logic [31:0] CRC_RESIDUE = 32'hDEBB20E3;

  logic [10:0] pos;  // index of the current byte, stops at its maximum
  logic [10:0] total;
  logic        done;
  logic [31:0] crc;

  logic [47:0] dst_mac, src_mac;
  logic [15:0] tci;
  logic        has_tag;

  // ---- Byte position ----
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pos  <= '0;
      done <= 1'b0;
    end else begin
      done <= rx_valid && rx_last;
      if (rx_valid) begin
        if (rx_last) pos <= '0;
        else if (pos != '1) pos <= pos + 1'b1;
      end
    end
  end

  always_ff @(posedge clk) if (rx_valid && rx_last) total <= (pos == '1) ? pos : pos + 1'b1;

  // ---- Delay line: the last 4 bytes are always held back ----
  logic [31:0] delay;

  always_ff @(posedge clk) if (rx_valid) delay <= {delay[23:0], rx_data};

  // Byte (pos - 4) leaves now, so the tag (bytes 12-15) leaves at pos 16-19
  wire in_tag = has_tag && pos >= 16 && pos <= 19;

  assign wr_valid = rx_valid && pos >= 11'(switch_pkg::FCS_BYTES) && !in_tag;
  assign wr_data  = delay[31:24];

  // ---- Header ----
  always_ff @(posedge clk) begin
    if (rx_valid) begin
      if (pos < 6) dst_mac <= {dst_mac[39:0], rx_data};
      else if (pos < 12) src_mac <= {src_mac[39:0], rx_data};
      else if (pos == 13) has_tag <= {delay[7:0], rx_data} == switch_pkg::TPID_CTAG;
      else if (pos == 14 || pos == 15) tci <= {tci[7:0], rx_data};
    end
  end

  // ---- Checks ----
  crc32 u_crc (
      .clk  (clk),
      .en   (rx_valid),
      .first(pos == '0),
      .data (rx_data),
      .crc  (crc)
  );

  wire [10:0] tag_len = has_tag ? 11'(switch_pkg::TAG_BYTES) : 11'd0;
  wire        len_ok = total >= 11'(switch_pkg::MIN_FRAME) && total <= 11'(MAX_FRAME) + tag_len;
  wire        fcs_ok = crc == CRC_RESIDUE;

  assign drop_length = done && !len_ok;
  assign drop_fcs    = done && len_ok && !fcs_ok;
  assign info_valid  = done && len_ok && fcs_ok;

  assign info.len     = total - 11'(switch_pkg::FCS_BYTES) - tag_len;
  assign info.dst_mac = dst_mac;
  assign info.src_mac = src_mac;
  assign info.has_tag = has_tag;
  assign {info.pcp, info.dei, info.vid} = has_tag ? tci : 16'b0;

endmodule
