// Sends one stored frame: inserts the 802.1Q tag, pads short frames, appends the FCS
// and keeps the minimum gap before the next frame.
//
// A frame is accepted when start and ready are both high.
// rd_data must always show the next stored byte; rd_en consumes it.
module egress_framer #(
    parameter int GAP = 20  // minimum idle cycles between frames
) (
    input logic clk,
    input logic rst_n,

    input  logic        start,
    output logic        ready,
    input  logic [10:0] len,      // stored length, without tag and FCS
    input  logic        add_tag,
    input  logic [15:0] tci,      // {PCP, DEI, VID}

    output logic       rd_en,
    input  logic [7:0] rd_data,

    output logic       tx_valid,
    output logic [7:0] tx_data,
    output logic       tx_last
);

  localparam logic [10:0] MIN_BODY = 11'(switch_pkg::MIN_FRAME - switch_pkg::FCS_BYTES);

  typedef enum logic [1:0] {
    IDLE,
    BODY,
    FCS,
    WAIT
  } state_t;

  state_t      state;
  logic [10:0] pos;       // byte index inside the current state
  logic [10:0] data_len;  // stored bytes plus tag
  logic [10:0] body_len;  // data_len plus padding
  logic        has_tag;
  logic [31:0] tag;
  logic [31:0] crc;
  logic [ 7:0] body_data;

  wire [10:0] new_len = len + (add_tag ? 11'(switch_pkg::TAG_BYTES) : 11'd0);

  wire in_tag = has_tag && pos >= 12 && pos <= 15;
  wire in_pad = pos >= data_len;

  assign ready = state == IDLE;
  assign rd_en = state == BODY && !in_tag && !in_pad;

  // ---- Sequencing ----
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= IDLE;
      pos   <= '0;
    end else begin
      pos <= pos + 1'b1;
      case (state)
        IDLE: begin
          pos <= '0;
          if (start) state <= BODY;
        end
        BODY:
        if (pos == body_len - 1'b1) begin
          state <= FCS;
          pos   <= '0;
        end
        FCS:
        if (tx_last) begin
          state <= WAIT;
          pos   <= '0;
        end
        WAIT: if (pos == 11'(GAP - 2)) state <= IDLE;  // IDLE is the last gap cycle
      endcase
    end
  end

  always_ff @(posedge clk) begin
    if (start && ready) begin
      data_len <= new_len;
      body_len <= new_len < MIN_BODY ? MIN_BODY : new_len;
      has_tag  <= add_tag;
      tag      <= {switch_pkg::TPID_CTAG, tci};
    end
  end

  // ---- Output bytes ----
  always_comb begin
    if (in_tag) body_data = tag[{~pos[1:0], 3'b000}+:8];  // most significant byte first
    else if (in_pad) body_data = 8'h00;
    else body_data = rd_data;
  end

  crc32 u_crc (
      .clk  (clk),
      .en   (state == BODY),
      .first(pos == '0),
      .data (body_data),
      .crc  (crc)
  );

  assign tx_valid = state == BODY || state == FCS;
  assign tx_data  = state == FCS ? ~crc[{pos[1:0], 3'b000}+:8] : body_data;
  assign tx_last  = state == FCS && pos == 11'(switch_pkg::FCS_BYTES - 1);

endmodule
