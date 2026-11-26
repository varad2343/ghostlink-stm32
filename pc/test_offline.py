# test_offline.py - checks that need no hardware (21 original + 10 GBN/RTO).
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# FakeBoard + FakeSerial emulate the firmware in memory and the real PC code runs against
# them. Run: python test_offline.py, last line should be 31/31 checks passed.
"""Offline tests (no hardware). A fake in-memory serial port emulates the
firmware rules from docs/PROTOCOL.md, so send_file and all five faults can be
exercised end to end.

Run:  python -I test_offline.py   (or: python test_offline.py)
"""
import os
import struct
import sys
import threading
import zlib

# script folder first on the path, python -I does not add it by itself
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gl_protocol as gp
import gl_faults
from gl_faults import FaultyLink
from gl_file import run_checked_transfer, send_file, test_data, read_back, start_file
from gl_sender import GhostLinkPC, SendFailed

gl_faults.INTERRUPT_PAUSE = 0.3      # keep the offline run quick (real value is 1.5 s)


# Software copy of the firmware: receives frames byte by byte, checks them and answers
# ACK / NACK / STATS / READ, with the same 13 counters.
class FakeBoard:
    """Firmware emulation: byte state machine + frame handling + counters."""

    # out = bytes the board has "sent" to the PC. state/body/need = byte-wise frame receiver.
    def __init__(self):
        self.stats = {name: 0 for name in gp.STATS_FIELDS}
        self.out = bytearray()
        self.state = 0
        self.body = bytearray()
        self.need = 0
        self.lock = threading.Lock()
        self.window = 1          # 1 = Stop-and-Wait; set by the RESET payload, like the firmware
        self.session_reset()
        # boot banner like the real board, the PC parser must skip it
        self.out += b"GHOSTLINK READY\r\n"

    # RESET: forget sequence state and file, clear the three per-file counters
    def session_reset(self):
        self.expected = 0
        self.last = None
        self.file_size = 0
        self.file_active = False
        self.file_buf = bytearray()
        self.stats["stored_chunks"] = 0
        self.stats["stored_bytes"] = 0
        self.stats["data_crc"] = 0

    def reply(self, ptype, seq, payload=b""):
        if ptype == gp.ACK:
            self.stats["acks_sent"] += 1
        if ptype == gp.NACK:
            self.stats["nacks_sent"] += 1
        self.out += gp.encode(ptype, seq, payload)

    # state 0 = looking for A5, 1 = got A5 expecting 5A, 2 = collecting header + payload + CRC
    def on_byte(self, b):
        if self.state == 0:
            if b == 0xA5:
                self.state = 1
        elif self.state == 1:
            if b == 0x5A:
                self.state = 2
                self.body = bytearray()
                self.need = gp.HEADER_LEN
            elif b != 0xA5:
                self.state = 0
        else:
            self.body.append(b)
            if len(self.body) == gp.HEADER_LEN:
                ver, _, _, length = struct.unpack_from("<BBHH", self.body)
                # bad version or too long: count it and hunt for A5 again
                if ver != 1 or length > 64:
                    self.stats["invalid_packets"] += 1
                    self.state = 0
                    return
                self.need = gp.HEADER_LEN + length + 4
            if len(self.body) == self.need:
                self.state = 0
                self.frame_done(bytes(self.body))

    def frame_done(self, body):
        _, ptype, seq, length = struct.unpack_from("<BBHH", body)
        data = body[:gp.HEADER_LEN + length]
        (rx_crc,) = struct.unpack_from("<I", body, gp.HEADER_LEN + length)
        # CRC mismatch: NACK 1, SEQ only echoed
        if gp.crc32(data) != rx_crc:
            self.stats["crc_errors"] += 1
            self.reply(gp.NACK, seq, b"\x01")
            return
        self.stats["frames_ok"] += 1
        payload = data[gp.HEADER_LEN:]
        if ptype == gp.DATA:
            # expected SEQ: store and ACK
            if seq == self.expected:
                if self.file_active and len(self.file_buf) + len(payload) > self.file_size:
                    self.reply(gp.NACK, seq, b"\x07")
                    return
                if self.file_active:
                    self.file_buf += payload
                self.stats["stored_chunks"] += 1
                self.stats["stored_bytes"] += len(payload)
                # running CRC32, previous value is the start value
                self.stats["data_crc"] = zlib.crc32(payload, self.stats["data_crc"]) & 0xFFFFFFFF
                self.last = seq
                self.expected = (seq + 1) & 0xFFFF
                self.reply(gp.ACK, seq)
            # same SEQ as the last stored chunk = duplicate: ACK again, do not store twice
            elif self.window == 1 and seq == self.last:
                self.stats["duplicates"] += 1
                self.reply(gp.ACK, seq)
            elif self.window == 1:
                self.stats["seq_errors"] += 1
                self.reply(gp.NACK, seq, b"\x06")
            else:
                # Go-Back-N rules, same as ghostlink.c: d = distance of seq ahead of expected
                d = (seq - self.expected) & 0xFFFF
                if d >= 0x8000 and self.last is not None:
                    self.stats["duplicates"] += 1      # already stored: re-ACK only
                    self.reply(gp.ACK, seq)
                elif d < self.window:
                    self.stats["seq_errors"] += 1      # normal GBN gap: drop silently
                else:
                    self.stats["seq_errors"] += 1      # beyond the window: real error
                    self.reply(gp.NACK, seq, b"\x06")
        elif ptype == gp.RESET:
            # optional 1-byte payload = window size W (empty = Stop-and-Wait)
            if len(payload) > 1 or (len(payload) == 1 and payload[0] > gp.MAX_WINDOW):
                self.reply(gp.NACK, seq, b"\x08")
                return
            self.window = payload[0] if len(payload) == 1 and payload[0] > 1 else 1
            self.session_reset()
            self.reply(gp.ACK, seq)
        # FILE_START: 4-byte payload. Size > 16384 -> NACK 7, size 0 or bad length -> NACK 8
        elif ptype == gp.FILE_START:
            if len(payload) != 4:
                self.reply(gp.NACK, seq, b"\x08")
                return
            (size,) = struct.unpack("<I", payload)
            if size > gp.MAX_FILE_SIZE:
                self.reply(gp.NACK, seq, b"\x07")
            elif size == 0:
                self.reply(gp.NACK, seq, b"\x08")
            else:
                self.file_size = size
                self.file_active = True
                self.file_buf = bytearray()
                self.reply(gp.ACK, seq)
        # READ_REQ: NACK 8 if count is 0 or > 60 or the range is not inside the stored bytes
        elif ptype == gp.READ_REQ:
            offset, count = struct.unpack("<HH", payload[:4])
            if count == 0 or count > 60 or offset + count > self.stats["stored_bytes"] \
                    or offset + count > len(self.file_buf):
                self.reply(gp.NACK, seq, b"\x08")
            else:
                self.reply(gp.READ_RSP, seq,
                           struct.pack("<H", offset) + bytes(self.file_buf[offset:offset + count]))
        # STATS_REQ: 13 counters in STATS_FIELDS order
        elif ptype == gp.STATS_REQ:
            self.out += gp.encode(gp.STATS_RSP, seq,
                                  struct.pack("<13I", *[self.stats[n] for n in gp.STATS_FIELDS]))
        else:
            # unknown type: NACK 4
            self.stats["invalid_packets"] += 1
            self.reply(gp.NACK, seq, b"\x04")


# Same methods as pyserial's Serial, wired to a FakeBoard.
class FakeSerial:
    """Minimal pyserial look-alike connected to a FakeBoard."""

    def __init__(self, board):
        self.board = board
        self.is_open = True

    # a closed port raises, like a real one
    def write(self, data):
        if not self.is_open:
            raise IOError("port closed")
        for b in data:
            self.board.on_byte(b)
        return len(data)

    def flush(self):
        pass

    @property
    def in_waiting(self):
        if not self.is_open:
            raise IOError("port closed")
        return len(self.board.out)

    # up to n bytes, or wait 5 ms like a real read with a short timeout
    def read(self, n=1):
        if not self.is_open:
            raise IOError("port closed")
        if not self.board.out:
            threading.Event().wait(0.005)
            return b""
        data = bytes(self.board.out[:n])
        del self.board.out[:n]
        return data

    def close(self):
        self.is_open = False

    def open(self):
        self.is_open = True

    def reset_input_buffer(self):
        self.board.out.clear()

    def reset_output_buffer(self):
        pass


# serial_factory for GhostLinkPC
def make_factory(board):
    return lambda port, baud: FakeSerial(board)


# ------------------------------------------------------------------ tests
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print("%s  %s %s" % ("PASS" if ok else "FAIL", name, detail))


def test_crc():
    check("crc32('123456789') == 0xCBF43926", gp.crc32(b"123456789") == 0xCBF43926)


# DATA, SEQ 0, payload "Hi": A5 5A 01 01 0000 0200 4869 (little-endian, 4869 = "Hi")
def test_example_frame():
    f = gp.encode(gp.DATA, 0, b"Hi")
    check("example frame header", f[:10] == bytes.fromhex("A55A0101000002004869"))


def test_round_trip():
    frame = gp.encode(gp.DATA, 1234, b"hello")
    pkts = gp.StreamParser().feed(frame)
    ok = len(pkts) == 1 and pkts[0].ptype == gp.DATA and pkts[0].seq == 1234 \
        and pkts[0].payload == b"hello"
    check("encode/parse round trip", ok)


# one frame byte by byte, and two frames in one read
def test_split_and_concat():
    p = gp.StreamParser()
    frame = gp.encode(gp.ACK, 7)
    got = []
    for b in frame:
        got += p.feed(bytes([b]))
    check("split packet (byte by byte)", len(got) == 1 and got[0].seq == 7)
    two = gp.encode(gp.DATA, 1, b"a") + gp.encode(gp.DATA, 2, b"bb")
    got = gp.StreamParser().feed(two)
    check("two packets in one read", [x.seq for x in got] == [1, 2])


# skip the banner and a corrupted frame, resync on the next good one,
# and skip a frame with an impossible LEN (255 > 64)
def test_resync():
    good = gp.encode(gp.DATA, 5, b"xyz")
    bad = bytearray(gp.encode(gp.DATA, 4, b"abc"))
    bad[9] ^= 0xFF      # payload byte flipped, CRC no longer matches
    stream = b"GHOSTLINK READY\r\n" + bytes(bad) + b"\x00\xA5" + good
    p = gp.StreamParser()
    got = p.feed(stream)
    check("banner skipped + corrupted frame resync",
          len(got) == 1 and got[0].seq == 5 and p.bad_frames >= 1)
    bad_len = bytes.fromhex("A55A01010000FF00") + good
    got = gp.StreamParser().feed(bad_len)
    check("bad LEN frame resync", len(got) == 1 and got[0].seq == 5)


def test_stats_decode():
    payload = struct.pack("<13I", *range(13))
    s = gp.decode_stats(payload)
    check("decode_stats order", s["frames_ok"] == 0 and s["data_crc"] == 10
          and s["uart_overruns"] == 12)


# 4000 bytes = 63 chunks (62 full + 1 of 32 bytes), no faults so no resends
def test_clean_transfer():
    board = FakeBoard()
    link = GhostLinkPC("FAKE", serial_factory=make_factory(board))
    data = test_data(4000)
    r = run_checked_transfer(link, data)
    check("clean 4000-byte transfer", r["passed"] and r["chunks"] == 63,
          "chunks=%d sha=%s" % (r["chunks"], "MATCH" if r["match"] else "MISMATCH"))
    check("clean: no retransmissions", link.counters["retransmissions"] == 0)


# fault at chunks 3 and 7: transfer must still pass, 2 injections, expected recovery counters
def test_fault(name, expect):
    board = FakeBoard()
    link = FaultyLink("FAKE", faults={name: {3, 7}}, serial_factory=make_factory(board))
    r = run_checked_transfer(link, test_data(2000))
    ok = r["passed"] and link.injected[name] == 2 and expect(link, r["diff"])
    check("fault %-12s" % name, ok,
          "injected=%d retrans=%d timeouts=%d dup=%d crc=%d"
          % (link.injected[name], link.counters["retransmissions"],
             link.counters["timeouts"], r["diff"]["duplicates"], r["diff"]["crc_errors"]))


def test_all_faults():
    board = FakeBoard()
    faults = {"corruption": {3}, "loss": {7}, "duplicate": {10},
              "ack_loss": {12}, "interruption": {15}}
    link = FaultyLink("FAKE", faults=faults, serial_factory=make_factory(board))
    r = run_checked_transfer(link, test_data(2000))
    check("all five faults together", r["passed"] and all(v == 1 for v in link.injected.values()),
          str(link.injected))


# NACK 7 (too big), NACK 8 (bad read), NACK 6 (wrong sequence); send_data() must raise on NACK 6
def test_rejections():
    board = FakeBoard()
    link = GhostLinkPC("FAKE", serial_factory=make_factory(board))
    link.reset()
    try:
        start_file(link, 20000)
        check("oversize FILE_START -> NACK 7", False)
    except SendFailed as e:
        check("oversize FILE_START -> NACK 7", e.reason == 7)
    pkt = link.request(gp.READ_REQ, gp.read_req_payload(0, 10))
    check("bad READ_REQ -> NACK 8", pkt.ptype == gp.NACK and pkt.nack_reason == 8)
    link.reset()
    link.send_data(b"first")
    pkt = link.exchange(gp.DATA, 5, b"x", (gp.ACK,))
    check("out-of-order seq -> NACK 6", pkt.ptype == gp.NACK and pkt.nack_reason == 6)
    try:
        link.seq = 9        # wrong SEQ on purpose
        link.send_data(b"y")
        check("send_data on NACK 6 raises SendFailed", False)
    except SendFailed as e:
        check("send_data on NACK 6 raises SendFailed", e.reason == 6)


# nothing reaches the board: 6 attempts, 6 timeouts, then SendFailed
def test_dead_link():
    board = FakeBoard()
    link = GhostLinkPC("FAKE", serial_factory=make_factory(board))
    link.reset()
    link._write = lambda frame: None          # nothing ever reaches the board
    try:
        link.send_data(b"z")
        check("dead link -> SendFailed after 6 attempts", False)
    except SendFailed:
        check("dead link -> SendFailed after 6 attempts",
              link.counters["sent"] == 6 and link.counters["timeouts"] == 6)


# ---- Go-Back-N window and adaptive timeout ----
# clean GBN for W = 2, 4, 8 (+ adaptive RTO for W = 8): must pass with no resends
def test_gbn_clean():
    for w, adaptive in ((2, False), (4, False), (8, False), (8, True)):
        board = FakeBoard()
        link = GhostLinkPC("FAKE", serial_factory=make_factory(board), window=w, adaptive=adaptive)
        r = run_checked_transfer(link, test_data(4000))
        check("GBN W=%d%s clean 4000 bytes" % (w, " adaptive" if adaptive else ""),
              r["passed"] and link.counters["retransmissions"] == 0 and board.window == w)


# all five faults in one GBN W=8 transfer, fixed and adaptive timeout.
# Only the corruption may cause a NACK (NACK 1), GBN gaps must not cause NACK 6.
def test_gbn_all_faults():
    for adaptive in (False, True):
        board = FakeBoard()
        faults = {"corruption": {3}, "loss": {7}, "duplicate": {10},
                  "ack_loss": {12}, "interruption": {15}}
        link = FaultyLink("FAKE", faults=faults, serial_factory=make_factory(board),
                          window=8, adaptive=adaptive)
        r = run_checked_transfer(link, test_data(2000))
        check("GBN W=8%s all five faults" % (" adaptive" if adaptive else ""),
              r["passed"] and all(v == 1 for v in link.injected.values())
              and r["diff"]["nacks_sent"] == 1, str(link.injected))


# GBN board: frame inside the window after a gap -> silently dropped (no NACK),
# frame beyond the window -> NACK 6. Dead link in GBN -> SendFailed after 6 timeouts.
def test_gbn_rules():
    board = FakeBoard()
    link = GhostLinkPC("FAKE", serial_factory=make_factory(board), window=4)
    link.reset()
    link.send_window([b"a", b"b"])
    link.ser.write(gp.encode(gp.DATA, 3, b"gap"))           # expected 2, 3 is inside the window
    check("GBN gap inside window -> silent drop", not board.out and board.stats["seq_errors"] == 1)
    pkt = link.exchange(gp.DATA, 9, b"far", (gp.ACK,))
    check("GBN beyond window -> NACK 6", pkt.ptype == gp.NACK and pkt.nack_reason == 6)
    link._write = lambda frame: None
    try:
        link.send_window([b"z"])
        check("GBN dead link -> SendFailed", False)
    except SendFailed:
        check("GBN dead link -> SendFailed", link.counters["timeouts"] == 6)


# Jacobson/Karels: first sample R -> RTO = R + 4 * R/2 = 3R (above the floor),
# a timeout doubles it, floor and ceiling hold, default stays a fixed 0.3 s
def test_rto():
    from gl_sender import RtoEstimator, RTO_MIN, RTO_MAX
    e = RtoEstimator(adaptive=True)
    e.sample(0.05)
    ok = abs(e.timeout() - 0.15) < 1e-9
    e.backoff()
    ok = ok and abs(e.timeout() - 0.30) < 1e-9
    for _ in range(50):
        e.sample(0.001)
    ok = ok and e.timeout() == RTO_MIN
    for _ in range(10):
        e.backoff()
    ok = ok and e.timeout() == RTO_MAX and RtoEstimator().timeout() == 0.3
    check("adaptive RTO (Jacobson/Karels, floor, ceiling, fixed 0.3 s)", ok)


# exit code 0 = everything passed
def main():
    test_crc()
    test_example_frame()
    test_round_trip()
    test_split_and_concat()
    test_resync()
    test_stats_decode()
    test_clean_transfer()
    # corruption: 2 CRC errors on the board, 2 CRC NACKs at the PC
    test_fault("corruption", lambda l, d: d["crc_errors"] == 2 and l.counters["crc_nacks"] == 2)
    # loss: 2 timeouts, no CRC error (the frame never arrived)
    test_fault("loss", lambda l, d: l.counters["timeouts"] == 2 and d["crc_errors"] == 0)
    # duplicate: 2 duplicates at the board, no resend needed
    test_fault("duplicate", lambda l, d: d["duplicates"] == 2 and l.counters["retransmissions"] == 0)
    # ack_loss: 2 ignored ACKs, 2 duplicates (the resend arrives a second time)
    test_fault("ack_loss", lambda l, d: d["duplicates"] == 2 and l.counters["ignored_acks"] == 2)
    # interruption: 2 timeouts, 2 duplicates
    test_fault("interruption", lambda l, d: l.counters["timeouts"] == 2 and d["duplicates"] == 2)
    test_all_faults()
    test_rejections()
    test_dead_link()
    test_gbn_clean()
    test_gbn_all_faults()
    test_gbn_rules()
    test_rto()
    passed = sum(results)
    print("\n%d/%d checks passed" % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
