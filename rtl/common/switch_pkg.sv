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

  typedef enum logic [1:0] {
    ACCEPT_ALL,
    ACCEPT_TAGGED,   // only frames with a VLAN tag
    ACCEPT_UNTAGGED  // untagged and priority-tagged (VID 0)
  } accept_t;

  typedef struct packed {
    logic        enable;
    accept_t     accept;
    logic [2:0]  pcp;     // for untagged frames
    logic [11:0] pvid;
  } port_cfg_t;

  typedef struct packed {
    logic [NUM_PORTS-1:0] members;
    logic [NUM_PORTS-1:0] untagged;
  } vlan_entry_t;

  // What an egress port needs to know about a queued frame, besides its slot
  typedef struct packed {
    logic [10:0] len;
    logic        add_tag;
    logic [15:0] tci;      // {PCP, DEI, VID}
  } frame_desc_t;

  // Reasons why forwarding drops a frame
  typedef enum logic [1:0] {
    DROP_RESERVED_DA,
    DROP_FRAME_TYPE,
    DROP_VLAN,
    DROP_NO_DEST
  } drop_reason_t;

endpackage
