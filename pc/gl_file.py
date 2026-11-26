# gl_file.py - send a whole file to the board and check it arrived intact.
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# Steps: RESET + FILE_START, 64-byte chunks, STATS, read back with READ_REQ (60 B per reply),
# compare SHA-256 of original and read-back copy. run_checked_transfer() adds the pass rules.
"""File transfer on top of GhostLinkPC: RESET, FILE_START, 64-byte chunks,
STATS check, READ_REQ readback and SHA-256 comparison (PC side only)."""
import hashlib
import time

import gl_protocol as gp
from gl_sender import SendFailed

CHUNK_SIZE = 64     # max payload of one DATA frame


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# Deterministic test file: same bytes every run so results can be compared.
# (i >> 8) changes the pattern every 256 bytes.
def test_data(size=2000):
    """Built-in deterministic test data."""
    return bytes((i * 7 + (i >> 8)) & 0xFF for i in range(size))


# The board must ACK. A NACK (e.g. 7 = over 16 KB) raises SendFailed.
def start_file(link, size):
    pkt = link.request(gp.FILE_START, gp.file_start_payload(size))
    if pkt.ptype != gp.ACK:
        raise SendFailed("FILE_START(%d) refused: NACK %s" % (size, pkt.nack_reason),
                         pkt.nack_reason)


# Read the stored file back in pieces, a READ_RSP carries at most MAX_READ = 60 bytes.
# Offset and length of every reply are checked.
def read_back(link, size):
    out = bytearray()
    while len(out) < size:
        count = min(gp.MAX_READ, size - len(out))
        pkt = link.request(gp.READ_REQ, gp.read_req_payload(len(out), count))
        if pkt.ptype != gp.READ_RSP:
            raise SendFailed("READ_REQ(%d,%d) refused: NACK %s"
                             % (len(out), count, pkt.nack_reason), pkt.nack_reason)
        offset, chunk = gp.decode_read_rsp(pkt.payload)
        if offset != len(out) or len(chunk) != count:
            raise SendFailed("bad READ_RSP: offset %d len %d" % (offset, len(chunk)))
        out += chunk
    return bytes(out)


# progress_cb(done, total) is called after every chunk (GUI progress bar and Stop).
def send_file(link, data, progress_cb=None):
    """Transfer `data`, read it back and compare. Returns a result dict."""
    data = bytes(data)
    sha_original = sha256(data)
    chunks = [data[i:i + CHUNK_SIZE] for i in range(0, len(data), CHUNK_SIZE)]
    # new session: board expects SEQ 0 again
    link.reset()
    start_file(link, len(data))
    # only the chunk sending is timed. perf_counter because monotonic() on Windows has 15.6 ms steps.
    t0 = time.perf_counter()
    if getattr(link, "window", 1) > 1:
        # Go-Back-N: the link handles the sliding window itself
        link.send_window(chunks, progress_cb)
    else:
        for i, chunk in enumerate(chunks):
            link.send_data(chunk)       # raises SendFailed if it cannot be delivered
            if progress_cb:
                progress_cb(i + 1, len(chunks))
    elapsed = time.perf_counter() - t0
    stats = link.get_stats()
    readback = read_back(link, len(data))
    sha_reconstructed = sha256(readback)
    pc_crc = gp.crc32(data)
    return {
        "size": len(data),
        "chunks": len(chunks),
        "elapsed": elapsed,
        "throughput": len(data) / elapsed if elapsed > 0 else 0.0,   # bytes/s
        "pc_crc": pc_crc,
        "stats": stats,
        # Check 1: every chunk stored exactly once. Chunk count, byte count and CRC32 must
        # match. The board's data_crc runs over accepted payloads, so a chunk stored twice
        # or missing makes it differ from pc_crc.
        "stored_ok": (stats["stored_chunks"] == len(chunks)
                      and stats["stored_bytes"] == len(data)
                      and stats["data_crc"] == pc_crc),
        "sha_original": sha_original,
        "sha_reconstructed": sha_reconstructed,
        # Check 2: read-back copy equals the original
        "match": sha_original == sha_reconstructed,
    }


# Used by the GUI and the tests. Adds STATS before/after and the pass rules.
def run_checked_transfer(link, data, progress_cb=None):
    """send_file() plus STATS before/after and the demo pass criteria:
    (1) every chunk stored exactly once (count, bytes, data CRC32 match),
    (2) reconstructed SHA-256 equals the original,
    (3) STM32 crc_errors increase equals packets the PC corrupted."""
    # most counters run since boot, so take before and after
    before = link.get_stats()
    result = send_file(link, data, progress_cb)
    diff = gp.diff_stats(before, result["stats"])
    # default {} so a plain GhostLinkPC (no 'injected') also works
    corrupted = getattr(link, "injected", {}).get("corruption", 0)
    result["before"] = before
    result["diff"] = diff
    result["corrupted"] = corrupted
    # Check 3: board CRC errors == corruptions we caused
    result["crc_ok"] = diff["crc_errors"] == corrupted
    result["passed"] = result["stored_ok"] and result["match"] and result["crc_ok"]
    return result
