package switch_pkg;

  localparam int NUM_PORTS = 4;  // fixed: one memory cycle per port, 4 bytes per word

  localparam logic [15:0] TPID_CTAG = 16'h8100;

  localparam int FCS_BYTES = 4;
  localparam int TAG_BYTES = 4;
  localparam int MIN_FRAME = 64;  // including FCS

  typedef struct packed {
    logic [10:0] len;  // stored length, without tag and FCS
    logic [47:0] dst_mac;
    logic [47:0] src_mac;
    logic        has_tag;
    logic [2:0]  pcp;
    logic        dei;
    logic [11:0] vid;
  } frame_info_t;

endpackage
