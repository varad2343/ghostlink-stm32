# gl_sender.py - PC end of the link: writes frames to the COM port and makes delivery reliable.
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# GhostLinkPC does Stop-and-Wait ARQ (and optional Go-Back-N): resend on timeout or CRC NACK,
# fail on any other NACK. gl_faults subclasses it to inject faults.
"""GhostLinkPC: Stop-and-Wait ARQ sender over a serial port.
Options (old behaviour is the default): window > 1 = Go-Back-N sliding
window (send_window), adaptive=True = Jacobson/Karels timeout (RtoEstimator).

Rules (PROTOCOL.md, "PC sender rules"):
  - timeout 0.3 s, max 6 attempts (1 + 5 retries)
  - ACK with the right seq            -> success
  - NACK reason 1 (CRC, any seq)      -> retransmit
  - any other NACK                    -> SendFailed immediately
  - all attempts used up              -> SendFailed
"""
import time

import gl_protocol as gp

# Wait per attempt. A normal reply takes a few ms (a 64-byte frame is ~7 ms on the wire
# at 115200), so 0.3 s is far above that but a lost frame is still repaired quickly.
ACK_TIMEOUT = 0.3
# 1 first try + 5 retries, then an explicit SendFailed instead of hanging.
MAX_ATTEMPTS = 6

# Limits for the adaptive timeout (adaptive=True only).
# Floor 0.1 s: clean RTTs measured on COM10 were a few ms (stop-and-wait) up to about
# 70 ms (last frame of a W=8 burst), so 0.1 s is above every normal RTT.
# Ceiling 2.0 s: the RTO doubles after repeated timeouts but never goes above this.
RTO_MIN = 0.1
RTO_MAX = 2.0

# perf_counter instead of time.monotonic(): on Windows monotonic() has 15.6 ms steps,
# too coarse for RTT samples of a few ms.
now = time.perf_counter


# Retransmission timeout (RTO). Two modes:
#   fixed    : always ACK_TIMEOUT (0.3 s)
#   adaptive : Jacobson/Karels as in TCP (RFC 6298):
#       first sample R : SRTT = R, RTTVAR = R / 2
#       later samples  : RTTVAR = 3/4 RTTVAR + 1/4 |SRTT - R|
#                        SRTT   = 7/8 SRTT   + 1/8 R
#       RTO = SRTT + 4 * RTTVAR, clamped to RTO_MIN..RTO_MAX
#     On a timeout the RTO doubles until a new sample arrives.
#     Karn's rule: the caller only passes samples of frames sent exactly once, since for a
#     resent frame we cannot tell which copy the ACK belongs to.
class RtoEstimator:
    def __init__(self, adaptive=False, initial=ACK_TIMEOUT):
        self.adaptive = adaptive
        self.srtt = None              # None = no sample yet
        self.rttvar = 0.0
        self.rto = initial
        self.samples = []             # every RTT sample in seconds (for the benchmark)

    def timeout(self):
        return self.rto if self.adaptive else ACK_TIMEOUT

    # r = RTT in seconds of a frame that was sent only once
    def sample(self, r):
        self.samples.append(r)
        if not self.adaptive:
            return
        if self.srtt is None:
            self.srtt, self.rttvar = r, r / 2
        else:
            self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - r)
            self.srtt = 0.875 * self.srtt + 0.125 * r
        self.rto = min(RTO_MAX, max(RTO_MIN, self.srtt + 4 * self.rttvar))

    # after a timeout: wait twice as long next time, up to RTO_MAX
    def backoff(self):
        if self.adaptive:
            self.rto = min(RTO_MAX, self.rto * 2)


class SendFailed(Exception):
    """Raised when a frame could not be delivered (explicit failure)."""

    def __init__(self, message, reason=None):
        super().__init__(message)
        self.reason = reason      # NACK reason code, or None for "no answer"


# pyserial is imported here so offline tests with a fake port do not need it.
#   timeout=0.02      : read() returns after at most 20 ms so the wait loops stay responsive
#   write_timeout=1.0 : a stuck write raises instead of hanging
# Default format is 8N1, as the board expects.
def open_serial(port, baud):
    import serial                 # pyserial
    return serial.Serial(port, baud, timeout=0.02, write_timeout=1.0)


# Usage:
#     link = GhostLinkPC("COM10")
#     link.reset()               # new session on the board
#     link.send_data(chunk)      # reliable, one chunk at a time
#     link.get_stats()           # board counters
# _write and _accept_ack are hooks that FaultyLink overrides.
class GhostLinkPC:
    # serial_factory: tests pass a fake port. log: optional log function.
    # window: 1 = Stop-and-Wait (default), 2..8 = Go-Back-N window size W.
    # adaptive: False = fixed 0.3 s timeout, True = Jacobson/Karels.
    def __init__(self, port, baud=115200, serial_factory=None, log=None,
                 window=1, adaptive=False):
        if not 1 <= window <= gp.MAX_WINDOW:
            raise ValueError("window must be 1..%d" % gp.MAX_WINDOW)
        self.window = window
        self.rto = RtoEstimator(adaptive)
        self.port = port
        self.baud = baud
        factory = serial_factory or open_serial
        self.ser = factory(port, baud)
        self.parser = gp.StreamParser()
        self.rx_queue = []            # parsed packets not yet consumed
        self.log = log or (lambda text: None)
        self.seq = 0                  # next DATA seq (u16), +1 per acknowledged chunk
        self.ctrl_seq = 0             # seq used for control frames (just echoed)
        self.chunk_index = 0          # DATA chunks sent since reset()
        self.attempt = 0              # attempt number of the current send (0 = first)
        self.counters = self.new_counters()

    # statistics shown in the "PC side" box of the GUI
    @staticmethod
    def new_counters():
        return {
            "sent": 0,                # DATA frames written (incl. retransmissions)
            "chunks_ok": 0,           # DATA chunks acknowledged
            "retransmissions": 0,
            "timeouts": 0,
            "acks_received": 0,
            "nacks_received": 0,
            "crc_nacks": 0,
            "ignored_acks": 0,        # real ACKs deliberately ignored (ACK-loss fault)
            "stale_replies": 0,       # replies with a seq we are not waiting for
            "send_failed": 0,
        }

    # ---------------- low level I/O (hooks for FaultyLink) ----------------
    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    # The one place where frames leave the PC. FaultyLink overrides it.
    def _write(self, frame):
        """Put bytes on the wire. FaultyLink overrides this."""
        self.ser.write(frame)
        self.ser.flush()

    # Hook for the ACK-loss fault, the normal link always accepts.
    def _accept_ack(self, pkt):
        """Return False to ignore a real ACK. FaultyLink overrides this."""
        return True

    # Read what the port has and parse it into rx_queue. Called in the wait loops.
    def _poll(self):
        """Read whatever is available and parse it into rx_queue."""
        try:
            # read everything waiting, or block up to 20 ms for one byte so we do not spin
            waiting = self.ser.in_waiting
            data = self.ser.read(waiting if waiting > 0 else 1)
        except Exception:
            # port may be closed during an interruption fault
            time.sleep(0.01)
            return
        if data:
            self.rx_queue.extend(self.parser.feed(data))

    def _wait_reply(self, seq, types, deadline):
        """Wait for a packet of one of `types` with this seq, or a CRC NACK.

        Returns the packet, or None on timeout. Other packets are counted as
        stale and dropped (e.g. the second ACK caused by a duplicate frame).
        """
        while now() < deadline:
            while self.rx_queue:
                pkt = self.rx_queue.pop(0)
                # CRC NACK is accepted with any SEQ: the board read the SEQ from a damaged
                # frame so it can't be trusted, we only need to know "resend".
                if pkt.ptype == gp.NACK and pkt.nack_reason == gp.NACK_CRC:
                    return pkt                # seq untrusted for reason 1
                if pkt.seq == seq and pkt.ptype in types:
                    return pkt
                self.counters["stale_replies"] += 1
                self.log("ignored stale reply: %s" % pkt)
            self._poll()
        return None

    # Discard input for a short time. reset() uses it so the boot banner or late ACKs
    # are not taken for answers to the new request.
    def drain(self, duration=0.05):
        """Read and discard input for a short time."""
        end = now() + duration
        while now() < end:
            self._poll()
        self.rx_queue.clear()

    # ---------------- DATA with Stop-and-Wait ----------------
    # Called once per 64-byte chunk by gl_file.send_file(). Raises SendFailed if the chunk
    # can't be delivered.
    def send_data(self, payload):
        """Send one DATA chunk reliably. Returns the number of attempts used."""
        # same SEQ on every retry so the board can recognise a repeat
        seq = self.seq
        frame = gp.encode(gp.DATA, seq, payload)   # built once, retries send the same bytes
        try:
            # attempt 0 = first send, 1..5 = resends
            for attempt in range(MAX_ATTEMPTS):
                self.attempt = attempt        # FaultyLink damages only attempt 0
                if attempt > 0:
                    self.counters["retransmissions"] += 1
                    self.log("chunk %d seq %d: retransmit (attempt %d)"
                             % (self.chunk_index, seq, attempt + 1))
                self.counters["sent"] += 1
                self._write(frame)
                sent_at = now()
                deadline = sent_at + self.rto.timeout()
                # inner loop so an ignored ACK (ACK-loss fault) keeps waiting until the deadline
                while True:
                    pkt = self._wait_reply(seq, (gp.ACK, gp.NACK), deadline)
                    # silence: frame or answer lost, resend
                    if pkt is None:
                        self.counters["timeouts"] += 1
                        self.rto.backoff()
                        self.log("chunk %d seq %d: timeout" % (self.chunk_index, seq))
                        break                                  # retransmit
                    if pkt.ptype == gp.ACK:
                        self.counters["acks_received"] += 1
                        # ACK-loss fault: keep waiting until the timeout and resend, the board
                        # then sees a duplicate and re-ACKs without storing it again.
                        if not self._accept_ack(pkt):
                            self.counters["ignored_acks"] += 1
                            continue                           # keep waiting -> timeout
                        self.counters["chunks_ok"] += 1
                        # Karn's rule: only a frame sent once gives a valid RTT sample
                        if attempt == 0:
                            self.rto.sample(now() - sent_at)
                        self.seq = (self.seq + 1) & 0xFFFF     # wraps after 65535
                        return attempt + 1
                    # NACK
                    self.counters["nacks_received"] += 1
                    reason = pkt.nack_reason
                    # NACK 1: board saw a damaged frame, retry
                    if reason == gp.NACK_CRC:
                        self.counters["crc_nacks"] += 1
                        self.log("chunk %d seq %d: NACK 1 (CRC)" % (self.chunk_index, seq))
                        break                                  # retransmit
                    # Any other NACK (4, 6, 7, 8): the frame arrived intact but is refused,
                    # resending would give the same answer, so fail now.
                    self.counters["send_failed"] += 1
                    raise SendFailed("seq %d rejected: NACK %s (%s)"
                                     % (seq, reason, gp.NACK_NAMES.get(reason, "?")), reason)
            self.counters["send_failed"] += 1
            raise SendFailed("seq %d: no ACK after %d attempts" % (seq, MAX_ATTEMPTS))
        # on success and failure, so the 0-based chunk index used by the fault injection stays right
        finally:
            self.chunk_index += 1

    # ---------------- control frames ----------------
    # Send a non-DATA frame with an explicit SEQ and wait for the reply. Retries on timeout
    # or CRC NACK (max 6). Other NACKs are returned to the caller (tests and the LED buttons
    # want to see them). Raises SendFailed if nothing came back.
    def exchange(self, ptype, seq, payload, reply_types):
        """Send a frame with an explicit seq and wait for its reply.

        Retries on timeout or CRC NACK (up to 6 attempts). Returns the reply
        packet, which may be a NACK; raises SendFailed if nothing came back.
        """
        frame = gp.encode(ptype, seq, payload)
        for attempt in range(MAX_ATTEMPTS):
            # direct write, not _write, so faults never hit control frames
            self.ser.write(frame)
            self.ser.flush()
            pkt = self._wait_reply(seq, tuple(reply_types) + (gp.NACK,),
                                   now() + ACK_TIMEOUT)
            if pkt is None:
                continue
            if pkt.ptype == gp.NACK and pkt.nack_reason == gp.NACK_CRC:
                continue
            return pkt
        raise SendFailed("%s: no reply after %d attempts"
                         % (gp.TYPE_NAMES.get(ptype, ptype), MAX_ATTEMPTS))

    # STATS_REQ, RESET, FILE_START, READ_REQ: picks the reply type and SEQ, calls exchange().
    def request(self, ptype, payload=b""):
        """Send a control frame (STATS_REQ, RESET, FILE_START, READ_REQ)."""
        reply = {gp.STATS_REQ: (gp.STATS_RSP,), gp.RESET: (gp.ACK,),
                 gp.FILE_START: (gp.ACK,), gp.READ_REQ: (gp.READ_RSP,),
                 gp.BENCH_REQ: (gp.BENCH_RSP,)}
        # separate SEQ counter, the board echoes it so we can match the reply
        seq = self.ctrl_seq
        self.ctrl_seq = (self.ctrl_seq + 1) & 0xFFFF
        return self.exchange(ptype, seq, payload, reply.get(ptype, (gp.ACK,)))

    # Start of every file transfer.
    def reset(self):
        """Start a new session on the board and locally."""
        self.drain(0.05)
        # payload = window size (empty for W = 1)
        pkt = self.request(gp.RESET, gp.reset_payload(self.window))
        if pkt.ptype != gp.ACK:
            raise SendFailed("RESET refused: %s" % pkt, pkt.nack_reason)
        self.seq = 0                  # board expects SEQ 0 again
        self.chunk_index = 0          # fault chunk numbers count from the RESET

    # ---------------- DATA with Go-Back-N ----------------
    # Send all chunks with a sliding window of self.window frames:
    #   - up to W frames in flight (sent, not yet ACKed)
    #   - base = oldest unACKed frame. ACKs are cumulative: ACK n = "everything up to n",
    #     so base jumps to n + 1
    #   - one timer, for the base frame. Timeout or CRC NACK -> go back and resend from
    #     base (the board discards everything after a gap)
    #   - MAX_ATTEMPTS timeouts/NACKs in a row without progress -> SendFailed
    # _write/_accept_ack see the same chunk_index/attempt values as in Stop-and-Wait,
    # so FaultyLink works unchanged.
    def send_window(self, chunks, progress_cb=None):
        n = len(chunks)
        seq0 = self.seq
        frames = [gp.encode(gp.DATA, (seq0 + i) & 0xFFFF, c) for i, c in enumerate(chunks)]
        tx_count = [0] * n            # writes per frame
        sent_at = [0.0] * n           # time of the last write of each frame
        acks_seen = [0] * n           # ACKs received per frame
        base = 0                      # oldest unACKed frame
        nxt = 0                       # next frame to write
        hi = 0                        # highest frame index written so far + 1
        no_progress = 0               # timeouts / CRC NACKs in a row on the same base
        deadline = None               # timer of the base frame
        while base < n:
            # 1. fill the window
            while nxt < n and nxt < base + self.window:
                self.chunk_index, self.attempt = nxt, tx_count[nxt]
                if tx_count[nxt] > 0:
                    self.counters["retransmissions"] += 1
                    self.log("chunk %d seq %d: retransmit (attempt %d)"
                             % (nxt, (seq0 + nxt) & 0xFFFF, tx_count[nxt] + 1))
                tx_count[nxt] += 1
                self.counters["sent"] += 1
                self._write(frames[nxt])
                sent_at[nxt] = now()
                if nxt == base:
                    deadline = sent_at[nxt] + self.rto.timeout()
                nxt += 1
                hi = max(hi, nxt)
            # 2. wait for one reply or the base timer
            pkt = self._next_packet(deadline)
            go_back = False
            if pkt is None:                                    # timer of base ran out
                self.counters["timeouts"] += 1
                self.rto.backoff()
                self.log("chunk %d seq %d: timeout" % (base, (seq0 + base) & 0xFFFF))
                go_back = True
            elif pkt.ptype == gp.NACK and pkt.nack_reason == gp.NACK_CRC:
                self.counters["nacks_received"] += 1
                self.counters["crc_nacks"] += 1
                self.log("chunk %d: NACK 1 (CRC) -> go back" % base)
                go_back = True
            elif pkt.ptype == gp.NACK:
                # other NACK = real protocol error
                self.counters["nacks_received"] += 1
                self.counters["send_failed"] += 1
                raise SendFailed("seq %d rejected: NACK %s (%s)" % (
                    pkt.seq, pkt.nack_reason, gp.NACK_NAMES.get(pkt.nack_reason, "?")),
                    pkt.nack_reason)
            elif pkt.ptype == gp.ACK:
                # only base..hi-1 can be ACKed (hi, not nxt: after a go-back, ACKs of
                # frames sent before it still count)
                k = (pkt.seq - (seq0 + base)) & 0xFFFF
                if k >= hi - base:
                    self.counters["stale_replies"] += 1        # old re-ACK (duplicate)
                    continue
                idx = base + k
                self.counters["acks_received"] += 1
                # attempt = ACKs of this frame seen before, so the ACK-loss fault drops the
                # first ACK even if the first copy of the frame was discarded
                self.chunk_index, self.attempt = idx, acks_seen[idx]
                acks_seen[idx] += 1
                if not self._accept_ack(pkt):                  # ACK-loss fault
                    self.counters["ignored_acks"] += 1
                    continue
                # Karn's rule
                if tx_count[idx] == 1:
                    self.rto.sample(now() - sent_at[idx])
                self.counters["chunks_ok"] += idx + 1 - base
                base = idx + 1
                nxt = max(nxt, base)          # never resend what is already ACKed
                no_progress = 0
                if progress_cb:
                    progress_cb(base, n)
                # restart the timer for the new base if it is in flight
                if base < nxt:
                    deadline = now() + self.rto.timeout()
                continue
            else:
                self.counters["stale_replies"] += 1
                continue
            if go_back:
                no_progress += 1
                if no_progress >= MAX_ATTEMPTS:
                    self.counters["send_failed"] += 1
                    raise SendFailed("seq %d: no ACK after %d attempts"
                                     % ((seq0 + base) & 0xFFFF, MAX_ATTEMPTS))
                nxt = base                                     # resend from base
        self.seq = (seq0 + n) & 0xFFFF
        self.chunk_index = n

    # next received packet, or None once `deadline` has passed
    def _next_packet(self, deadline):
        while True:
            if self.rx_queue:
                return self.rx_queue.pop(0)
            if now() >= deadline:
                return None
            self._poll()

    # BENCH_REQ, returns the decode_bench() dict
    def crc_bench(self):
        pkt = self.request(gp.BENCH_REQ)
        if pkt.ptype != gp.BENCH_RSP:
            raise SendFailed("BENCH_REQ refused: %s" % pkt, pkt.nack_reason)
        return gp.decode_bench(pkt.payload)

    # the 13 board counters as a dict (gl_protocol.STATS_FIELDS)
    def get_stats(self):
        pkt = self.request(gp.STATS_REQ)
        if pkt.ptype != gp.STATS_RSP:
            raise SendFailed("STATS_REQ refused: %s" % pkt, pkt.nack_reason)
        return gp.decode_stats(pkt.payload)
