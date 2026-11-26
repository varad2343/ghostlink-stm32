# hw_test.py - command-line test against the real board (needs hardware).
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# Checks CRC, STATS, a clean 4000-byte transfer, the five faults and NACK 6/7/8.
# Run: python hw_test.py COM10. Exit code is non-zero if any check failed.
"""Hardware test for GhostLink Lite.  Usage:  python hw_test.py COM10

Prints PASS/FAIL per check and a total; exits nonzero on any failure.
"""
import sys
import time

import gl_protocol as gp
from gl_faults import FaultyLink
from gl_file import run_checked_transfer, start_file, test_data
from gl_sender import GhostLinkPC, SendFailed

results = []    # one bool per check, counted in main()


def check(name, ok, detail=""):
    results.append(ok)
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", name, detail))


# Look for the boot banner, then ask for STATS to see that the board answers frames.
def banner_and_stats(port):
    link = GhostLinkPC(port)
    try:
        # Opening the port does not reboot the board, so the banner is only seen
        # after a fresh reset.
        time.sleep(0.3)
        raw = link.ser.read(link.ser.in_waiting or 1)
        if b"SELFTEST FAIL" in raw:
            check("banner", False, "board reports CRC SELFTEST FAIL")
        else:
            check("banner (optional)", True,
                  "seen" if b"GHOSTLINK READY" in raw else "not seen (board already running)")
        stats = link.get_stats()
        check("STATS_REQ answered", True, "frames_ok=%d" % stats["frames_ok"])
    except SendFailed as e:
        check("STATS_REQ answered", False, str(e))
    finally:
        link.close()


# fault-free 4000-byte transfer: stored once, SHA-256 equal, no unexpected CRC errors
def clean_transfer(port):
    link = GhostLinkPC(port)
    try:
        r = run_checked_transfer(link, test_data(4000))
        check("clean 4000-byte transfer", r["stored_ok"] and r["crc_ok"],
              "chunks=%d stored=%d bytes=%d %.2f s"
              % (r["chunks"], r["stats"]["stored_chunks"], r["stats"]["stored_bytes"], r["elapsed"]))
        check("clean SHA-256 match", r["match"], r["sha_reconstructed"][:16])
    except SendFailed as e:
        check("clean 4000-byte transfer", False, str(e))
    finally:
        link.close()


# One transfer with fault `name` injected at chunks 3 and 7. `expect(link, diff)` checks
# the counters typical for that fault. Passes if the transfer passed, the fault was
# injected exactly twice and expect() is true.
def fault_case(port, name, expect):
    link = FaultyLink(port, faults={name: {3, 7}})
    try:
        r = run_checked_transfer(link, test_data(2000))
        d = r["diff"]
        ok = r["passed"] and link.injected[name] == 2 and expect(link, d)
        check("fault %s" % name, ok,
              "injected=%d retrans=%d timeouts=%d stm_dup=%d stm_crc=%d SHA %s"
              % (link.injected[name], link.counters["retransmissions"],
                 link.counters["timeouts"], d["duplicates"], d["crc_errors"],
                 "MATCH" if r["match"] else "MISMATCH"))
    except SendFailed as e:
        check("fault %s" % name, False, str(e))
    finally:
        link.close()


# things the board must refuse: too big file -> NACK 7, read with nothing stored -> NACK 8,
# out-of-order sequence number -> NACK 6
def rejections(port):
    link = GhostLinkPC(port)
    try:
        link.reset()
        try:
            # one byte over the 16 KB buffer, e.reason holds the NACK code
            start_file(link, gp.MAX_FILE_SIZE + 1)
            check("oversize FILE_START -> NACK 7", False, "was ACKed")
        except SendFailed as e:
            check("oversize FILE_START -> NACK 7", e.reason == gp.NACK_TOO_BIG, str(e))

        link.reset()
        # nothing stored after RESET, so reading 10 bytes is out of range
        pkt = link.request(gp.READ_REQ, gp.read_req_payload(0, 10))
        check("bad READ_REQ -> NACK 8",
              pkt.ptype == gp.NACK and pkt.nack_reason == gp.NACK_BAD_RANGE, str(pkt))

        link.reset()
        # 10 good chunks (SEQ 0..9), board now expects SEQ 10
        for i in range(10):
            link.send_data(bytes([i]) * 8)
        # exchange() returns the NACK so we can look at the reason
        pkt = link.exchange(gp.DATA, 15, b"out of order", (gp.ACK,))
        check("out-of-order seq 15 (expected 10) -> NACK 6",
              pkt.ptype == gp.NACK and pkt.nack_reason == gp.NACK_BAD_SEQ, str(pkt))
    except SendFailed as e:
        check("rejection tests", False, str(e))
    finally:
        link.close()


# exit code: 2 = no port given, 0 = all checks passed, 1 = at least one failed
def main():
    if len(sys.argv) < 2:
        print("usage: python hw_test.py COM10")
        return 2
    port = sys.argv[1]
    check("CRC self-test vector 0xCBF43926", gp.crc32(b"123456789") == 0xCBF43926)
    banner_and_stats(port)
    clean_transfer(port)
    # corruption: 2 CRC errors on the board and 2 CRC NACKs at the PC
    fault_case(port, "corruption",
               lambda l, d: d["crc_errors"] == 2 and l.counters["crc_nacks"] == 2)
    # loss: >= 2 timeouts (">=" because a real link may add extras)
    fault_case(port, "loss", lambda l, d: l.counters["timeouts"] >= 2)
    # duplicate: board counts 2 duplicates and still stores each chunk once
    fault_case(port, "duplicate", lambda l, d: d["duplicates"] == 2)
    # ack_loss: 2 ACKs ignored -> 2 resends -> 2 duplicates at the board
    fault_case(port, "ack_loss",
               lambda l, d: d["duplicates"] == 2 and l.counters["ignored_acks"] == 2)
    # interruption: replies lost while the port was closed
    fault_case(port, "interruption",
               lambda l, d: l.counters["timeouts"] >= 2 and l.counters["retransmissions"] >= 2)
    rejections(port)
    passed = sum(results)
    print("\nTOTAL: %d/%d checks passed" % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
