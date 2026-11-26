# gl_faults.py - FaultyLink: GhostLinkPC with PC-side fault injection for the demo.
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# Only damages what the PC sends or ignores what it receives, never fakes a board reply.
"""FaultyLink: GhostLinkPC plus PC-side fault injection.

Every fault is applied on the FIRST attempt only of the chosen chunk indexes
(0-based, counted since reset()), so the retry is real recovery. The PC never
fakes a reply: it only damages what it sends or ignores what it receives.
"""
import time

from gl_sender import GhostLinkPC

# corruption   = flip a byte after the CRC was made -> board: CRC error, NACK 1
# loss         = frame not sent -> no answer -> timeout, resend
# duplicate    = same frame twice -> board must not store it twice
# ack_loss     = ignore the board's real ACK -> timeout, resend -> duplicate at the board
# interruption = close the port for a while (like pulling the USB cable)
FAULTS = ["corruption", "loss", "duplicate", "ack_loss", "interruption"]

INTERRUPT_PAUSE = 1.5   # seconds the port stays closed


# Faults only hit the first attempt of the chosen chunks, so the resend is clean and the
# transfer really recovers. Chunk numbers are 0-based, counted from reset().
class FaultyLink(GhostLinkPC):
    # faults = {"corruption": {3}, "loss": {7}, ...}
    # injected counts how often each fault was applied (GUI and run_checked_transfer use it).
    # window/adaptive are passed on to GhostLinkPC.
    def __init__(self, port, baud=115200, faults=None, serial_factory=None, log=None,
                 window=1, adaptive=False):
        super().__init__(port, baud, serial_factory=serial_factory, log=log,
                         window=window, adaptive=adaptive)
        self.faults = {name: set() for name in FAULTS}
        for name, chunks in (faults or {}).items():
            if name not in self.faults:
                raise ValueError("unknown fault %r" % name)
            self.faults[name] = set(chunks)
        self.injected = {name: 0 for name in FAULTS}

    # first attempt of a chunk that is in this fault's set
    def _active(self, name):
        return self.attempt == 0 and self.chunk_index in self.faults[name]

    # Replaces GhostLinkPC._write, every DATA frame goes through here.
    def _write(self, frame):
        # LOSS: write nothing
        if self._active("loss"):
            self.injected["loss"] += 1
            self.log("FAULT loss: chunk %d not written" % self.chunk_index)
            return
        # CORRUPTION: send a damaged copy
        if self._active("corruption"):
            damaged = bytearray(frame)
            # Index 8 = first payload byte (2 marker + 6 header before it). A frame with
            # no payload is 12 bytes, so flip byte 3 (TYPE) instead. The CRC was computed
            # before the flip, so the board's check fails -> NACK 1.
            damaged[8 if len(frame) > 12 else 3] ^= 0xFF    # first payload byte
            self.injected["corruption"] += 1
            self.log("FAULT corruption: chunk %d byte flipped after CRC" % self.chunk_index)
            super()._write(bytes(damaged))
            return
        super()._write(frame)
        # DUPLICATE: send the good frame again
        if self._active("duplicate"):
            self.injected["duplicate"] += 1
            self.log("FAULT duplicate: chunk %d written twice" % self.chunk_index)
            super()._write(frame)
        # INTERRUPTION: frame sent, then the port is closed for 1.5 s. The ACK is lost,
        # we time out and resend, and the board sees a duplicate.
        if self._active("interruption"):
            self.injected["interruption"] += 1
            self.log("FAULT interruption: closing port for %.1f s" % INTERRUPT_PAUSE)
            self.ser.close()
            time.sleep(INTERRUPT_PAUSE)
            self.ser.open()
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            # fresh parser, forget any half frame
            self.parser = type(self.parser)()
            self.rx_queue.clear()
            self.log("FAULT interruption: port reopened, buffers flushed")

    # ACK-LOSS: returning False makes send_data() wait until timeout and resend.
    def _accept_ack(self, pkt):
        if self._active("ack_loss"):
            self.injected["ack_loss"] += 1
            self.log("FAULT ack_loss: ignoring real ACK seq %d" % pkt.seq)
            return False
        return True
