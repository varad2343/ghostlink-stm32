# gl_protocol.py - GhostLink frame format, CRC32, encoder and stream parser.
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# Works on bytes only, no serial port, so it can be tested without hardware.
"""GhostLink Lite wire protocol: constants, CRC32, encode(), StreamParser.

Frame (little-endian):
    A5 5A | VER(1) | TYPE(1) | SEQ(u16) | LEN(u16, 0..64) | PAYLOAD | CRC32(u32)
CRC32 (zlib / IEEE) covers VER..PAYLOAD, not the start marker.
"""
import struct
import zlib
from dataclasses import dataclass

# start marker, the receiver searches the stream for it
START = b"\xA5\x5A"
VERSION = 1
MAX_PAYLOAD = 64        # board buffers are sized for this
HEADER_LEN = 6          # VER, TYPE, SEQ(2), LEN(2), marker not counted
OVERHEAD = 2 + HEADER_LEN + 4   # marker + header + CRC

# Message types
DATA = 0x01
ACK = 0x02
NACK = 0x03             # first payload byte = reason code
STATS_REQ = 0x10
STATS_RSP = 0x11
RESET = 0x20            # new session, clears the per-file counters
FILE_START = 0x30       # announces the file size
READ_REQ = 0x40
READ_RSP = 0x41
BENCH_REQ = 0x50        # board times its CRC32
BENCH_RSP = 0x51

# only used to make log text readable
TYPE_NAMES = {
    DATA: "DATA", ACK: "ACK", NACK: "NACK", STATS_REQ: "STATS_REQ",
    STATS_RSP: "STATS_RSP", RESET: "RESET", FILE_START: "FILE_START",
    READ_REQ: "READ_REQ", READ_RSP: "READ_RSP",
    BENCH_REQ: "BENCH_REQ", BENCH_RSP: "BENCH_RSP",
}

# NACK reason codes (first payload byte of a NACK). Only the ones the PC side uses:
#   1 = CRC mismatch, frame damaged -> resend
#   4 = unknown TYPE
#   6 = wrong sequence number
#   7 = too big, e.g. file over the 16 KB buffer
#   8 = bad range, e.g. reading outside the stored file
NACK_CRC = 1
NACK_UNKNOWN_TYPE = 4
NACK_BAD_SEQ = 6
NACK_TOO_BIG = 7
NACK_BAD_RANGE = 8

NACK_NAMES = {
    NACK_CRC: "CRC mismatch",
    NACK_UNKNOWN_TYPE: "unknown type",
    NACK_BAD_SEQ: "unexpected seq",
    NACK_TOO_BIG: "too big",
    NACK_BAD_RANGE: "bad range",
}

# Board limits: 16 KB file buffer (bigger -> NACK 7), a READ_RSP carries at most
# 60 data bytes so reading a file back takes many requests.
MAX_FILE_SIZE = 16384
MAX_READ = 60
# GL_MAX_WINDOW in ghostlink.h. 8 frames x 76 bytes = 608 fit in the 1024-byte RX ring.
MAX_WINDOW = 8

# STATS_RSP: 13 x u32 = 52 bytes. No names on the wire, so the order must match the firmware.
#   frames_ok        frames that passed all checks
#   crc_errors       CRC mismatch
#   invalid_packets  bad version, length or unknown type
#   duplicates       same SEQ as the last chunk: re-ACKed, not stored twice
#   seq_errors       wrong sequence number
#   timeouts         frames that never finished
#   acks_sent / nacks_sent
#   stored_chunks / stored_bytes   file buffer content
#   data_crc         CRC32 over all stored payload bytes
#   ring_drops, uart_overruns      bytes lost in the RX ring / UART (should stay 0)
STATS_FIELDS = [
    "frames_ok", "crc_errors", "invalid_packets", "duplicates", "seq_errors",
    "timeouts", "acks_sent", "nacks_sent", "stored_chunks", "stored_bytes",
    "data_crc", "ring_drops", "uart_overruns",
]
# Per-file values, cleared by RESET, so they are shown as absolute numbers.
# The other counters run since boot, so we show after - before (diff_stats).
PER_FILE_FIELDS = ["stored_chunks", "stored_bytes", "data_crc"]


def crc32(data):
    """CRC-32/IEEE, same as zlib. crc32(b'123456789') == 0xCBF43926."""
    return zlib.crc32(data) & 0xFFFFFFFF


def encode(ptype, seq, payload=b""):
    """Build one complete frame as bytes."""
    payload = bytes(payload)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload longer than 64 bytes")
    # "<BBHH" = VER TYPE SEQ LEN, seq wrapped to 16 bits
    body = struct.pack("<BBHH", VERSION, ptype, seq & 0xFFFF, len(payload)) + payload
    # CRC over the body only, not the marker
    return START + body + struct.pack("<I", crc32(body))


@dataclass
class Packet:
    ptype: int
    seq: int
    payload: bytes

    @property
    def name(self):
        return TYPE_NAMES.get(self.ptype, "0x%02X" % self.ptype)

    # reason code for a NACK, else None
    @property
    def nack_reason(self):
        if self.ptype == NACK and len(self.payload) >= 1:
            return self.payload[0]
        return None

    def __str__(self):
        text = "%s seq=%d len=%d" % (self.name, self.seq, len(self.payload))
        if self.ptype == NACK:
            text += " reason=%s" % self.nack_reason
        return text


# A serial read can hold half a frame, two frames, or the plain-text boot banner,
# so the parser buffers the leftovers. Used by gl_sender._poll() on every read.
class StreamParser:
    """Turns an arbitrary byte stream into Packets.

    Bytes may arrive split or several frames at once. Anything that is not a
    valid frame (e.g. the plain-text boot banner) is skipped. A bad frame
    (wrong VER, LEN > 64, CRC mismatch) skips 2 bytes and searches again.
    """

    def __init__(self):
        self.buf = bytearray()      # received, not yet parsed
        self.bad_frames = 0         # skipped invalid frames (used in tests)

    # Returns every complete valid packet that can be cut out now (0, 1 or more).
    def feed(self, data):
        self.buf += data
        packets = []
        while True:
            start = self.buf.find(START)
            if start < 0:
                # no marker: nothing useful, but keep a trailing A5 since the
                # 5A may come in the next read
                if self.buf.endswith(b"\xA5"):
                    del self.buf[:-1]
                else:
                    self.buf.clear()
                break
            if start > 0:
                del self.buf[:start]          # drop junk / banner text
            if len(self.buf) < 2 + HEADER_LEN:
                break                         # wait for the header
            ver, ptype, seq, length = struct.unpack_from("<BBHH", self.buf, 2)
            # Bad header: probably not a real frame start. Skip only the 2 marker
            # bytes (LEN may be wrong, a real frame could start inside) and search
            # again. This is the resync.
            if ver != VERSION or length > MAX_PAYLOAD:
                self.bad_frames += 1
                del self.buf[:2]
                continue
            total = OVERHEAD + length
            if len(self.buf) < total:
                break                         # wait for the rest
            body = bytes(self.buf[2:2 + HEADER_LEN + length])   # what the CRC covers
            (rx_crc,) = struct.unpack_from("<I", self.buf, 2 + HEADER_LEN + length)
            # CRC mismatch: same resync. The frame is lost here, the sender sees a
            # timeout or a NACK 1 and resends.
            if crc32(body) != rx_crc:
                self.bad_frames += 1
                del self.buf[:2]
                continue
            packets.append(Packet(ptype, seq, body[HEADER_LEN:]))
            del self.buf[:total]
        return packets


def decode_stats(payload):
    """STATS_RSP payload (52 bytes) -> dict with the PROTOCOL.md names."""
    if len(payload) != 4 * len(STATS_FIELDS):
        raise ValueError("STATS_RSP must be 52 bytes, got %d" % len(payload))
    values = struct.unpack("<13I", payload)
    return dict(zip(STATS_FIELDS, values))


def diff_stats(before, after):
    """Cumulative counters as after - before; per-file values as absolute."""
    result = {}
    for name in STATS_FIELDS:
        if name in PER_FILE_FIELDS:
            result[name] = after[name]
        else:
            # masked to 32 bits so a counter roll-over still gives the right difference
            result[name] = (after[name] - before[name]) & 0xFFFFFFFF
    return result


# RESET payload = window size W as one byte. W = 1 sends an empty payload,
# same as the old code, so the board stays in Stop-and-Wait.
def reset_payload(window=1):
    return b"" if window <= 1 else bytes([window])


# BENCH_RSP: runs, cycles (16 MHz CPU cycles for all runs), fold (32-bit sum of the
# CRC results) and impl (0 = bitwise CRC, 1 = table CRC).
def decode_bench(payload):
    runs, cycles, fold = struct.unpack_from("<III", payload, 0)
    return {"runs": runs, "cycles": cycles, "fold": fold, "impl": payload[12]}


# FILE_START payload = file size, u32
def file_start_payload(size):
    return struct.pack("<I", size)


# READ_REQ payload = offset(u16) + count(u16)
def read_req_payload(offset, count):
    return struct.pack("<HH", offset, count)


def decode_read_rsp(payload):
    """READ_RSP payload -> (offset, data)."""
    (offset,) = struct.unpack_from("<H", payload, 0)
    return offset, bytes(payload[2:])
