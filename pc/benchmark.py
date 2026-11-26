# benchmark.py - speed of the ARQ modes on the real board, one CSV row per run plus a summary log.
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
#
# Modes:
#   saw    Stop-and-Wait, fixed 0.3 s timeout (baseline)
#   gbn8a  Go-Back-N W=8, adaptive (Jacobson/Karels) timeout (optimized)
#   gbn2   Go-Back-N W=2, fixed 0.3 s   } only clean + all5, to show
#   gbn4   Go-Back-N W=4, fixed 0.3 s   } the effect of the window size
# Conditions: clean, each of the five faults alone, all five together.
# time = DATA phase only: first DATA write until the ACK of the last chunk
# (RESET, FILE_START, STATS and readback are not included).
# PASS = SHA-256 MATCH + chunks/bytes/data CRC right on the board + board CRC errors ==
# corruptions + every planned fault injected + no bytes lost in the board UART
# (ring_drops and uart_overruns both 0).
#
# python pc\benchmark.py COM10                 (full plan, 5 repeats)
# python pc\benchmark.py COM10 --reps 1 --sizes 1000
# python pc\benchmark.py FAKE --fake           (offline smoke test)
import argparse
import csv
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gl_faults
import gl_protocol as gp
from gl_faults import FaultyLink
from gl_file import run_checked_transfer, test_data
from gl_sender import SendFailed

# mode -> (window, adaptive)
MODES = {"saw": (1, False), "gbn8a": (8, True), "gbn2": (2, False), "gbn4": (4, False)}
# Each fault at one chunk, "all5" uses all of them in one transfer. All chunk numbers
# are below 16 so they also hit the 1000-byte file (16 chunks).
FAULT_AT = {"corruption": 3, "loss": 7, "duplicate": 10, "ack_loss": 12, "interruption": 15}
CONDITIONS = ["clean"] + list(FAULT_AT) + ["all5"]
PLAN = {"saw": CONDITIONS, "gbn8a": CONDITIONS, "gbn2": ["clean", "all5"], "gbn4": ["clean", "all5"]}

BAUD = 115200
BITS_PER_BYTE = 10            # 8N1 = start bit + 8 data bits + stop bit

FIELDS = ["mode", "window", "adaptive", "size", "condition", "rep", "time_s", "throughput_Bps",
          "frames_sent", "acks_received", "retransmissions", "timeouts", "nack_crc",
          "stm_crc_errors", "stm_duplicates", "stm_seq_errors", "stm_ring_drops",
          "stm_uart_overruns", "injected", "sha256", "result", "error"]


# Theoretical best for DATA only: each 64-byte payload costs 64 + 12 bytes on the wire
# (A5 5A, header 6, CRC 4). ACKs go the other way (full duplex), so they cost no DATA time.
def uart_limit(payload=gp.MAX_PAYLOAD):
    return BAUD / BITS_PER_BYTE * payload / (payload + gp.OVERHEAD)


def faults_for(condition):
    if condition == "clean":
        return {}
    if condition == "all5":
        return {k: {v} for k, v in FAULT_AT.items()}
    return {condition: {FAULT_AT[condition]}}


# One transfer -> (CSV row dict, list of RTT samples, list of clean-safe samples).
def one_run(port, mode, size, condition, rep, factory=None):
    window, adaptive = MODES[mode]
    faults = faults_for(condition)
    link = FaultyLink(port, faults=faults, serial_factory=factory, window=window, adaptive=adaptive)
    row = {"mode": mode, "window": window, "adaptive": int(adaptive), "size": size,
           "condition": condition, "rep": rep}
    try:
        r = run_checked_transfer(link, test_data(size))
        c, d = link.counters, r["diff"]
        injected_ok = all(link.injected[k] == 1 for k in faults) and \
            sum(link.injected.values()) == len(faults)
        row.update({
            "time_s": "%.4f" % r["elapsed"], "throughput_Bps": "%.1f" % r["throughput"],
            "frames_sent": c["sent"], "acks_received": c["acks_received"],
            "retransmissions": c["retransmissions"], "timeouts": c["timeouts"],
            "nack_crc": c["crc_nacks"], "stm_crc_errors": d["crc_errors"],
            "stm_duplicates": d["duplicates"], "stm_seq_errors": d["seq_errors"],
            "stm_ring_drops": d["ring_drops"], "stm_uart_overruns": d["uart_overruns"],
            "injected": sum(link.injected.values()),
            "sha256": "MATCH" if r["match"] else "MISMATCH",
            "result": "PASS" if (r["passed"] and injected_ok and d["ring_drops"] == 0
                                 and d["uart_overruns"] == 0) else "FAIL",
            "error": "",
        })
    except SendFailed as e:
        row.update({"sha256": "NOT DONE", "result": "FAIL", "error": str(e)})
    finally:
        link.close()
    return row, list(link.rto.samples)


def stats_line(v):
    if not v:
        return "n/a"
    sd = statistics.stdev(v) if len(v) > 1 else 0.0
    return "mean %.3f med %.3f sd %.3f min %.3f max %.3f" % (
        statistics.mean(v), statistics.median(v), sd, min(v), max(v))


def summary(rows, rtts, args, t_start, t_end, firmware):
    lim = uart_limit()
    out = ["GhostLink ARQ benchmark",
           "start %s   end %s   port %s   reps %d   runs %d" % (t_start, t_end, args.port, args.reps, len(rows)),
           "firmware: %s" % firmware,
           "Theoretical UART limit (DATA direction): %d baud / %d bits per byte x 64/(64+%d) = %.0f B/s"
           % (BAUD, BITS_PER_BYTE, gp.OVERHEAD, lim),
           "time = DATA phase only: first DATA write until ACK of the last chunk",
           "       (RESET, FILE_START, STATS and readback not included).",
           "Conditions with 'interruption' include its 1.5 s port-closed pause.",
           "Faults: " + ", ".join("%s@chunk %d" % kv for kv in FAULT_AT.items()) + "; all5 = all together.",
           ""]
    for size in args.sizes:
        out.append("=== size %d bytes ===" % size)
        out.append("%-6s %-12s | time s: %-48s | B/s: %-52s | eff%% | retx | tmo | MATCH | PASS"
                   % ("mode", "condition", "", ""))
        for mode in args.modes:
            for cond in PLAN[mode]:
                g = [r for r in rows if r["mode"] == mode and r["size"] == size and r["condition"] == cond]
                if not g:
                    continue
                ok = [r for r in g if r.get("time_s")]
                t = [float(r["time_s"]) for r in ok]
                b = [float(r["throughput_Bps"]) for r in ok]
                st = stats_line(b).replace("%.3f", "")
                out.append("%-6s %-12s | %-56s | %-60s | %4.1f | %4.1f | %3.1f | %d/%d | %d/%d" % (
                    mode, cond, stats_line(t),
                    "mean %.0f med %.0f sd %.0f min %.0f max %.0f" % (
                        statistics.mean(b), statistics.median(b),
                        statistics.stdev(b) if len(b) > 1 else 0, min(b), max(b)) if b else "n/a",
                    100 * statistics.mean(b) / lim if b else 0,
                    statistics.mean(int(r["retransmissions"]) for r in ok) if ok else 0,
                    statistics.mean(int(r["timeouts"]) for r in ok) if ok else 0,
                    sum(r["sha256"] == "MATCH" for r in g), len(g),
                    sum(r["result"] == "PASS" for r in g), len(g)))
        out.append("")
    out.append("RTT samples in ms (Karn's rule: only frames sent once; write -> ACK; in Go-Back-N")
    out.append("this includes waiting behind earlier frames of the same burst):")
    for key in sorted(rtts):
        v = rtts[key]
        if v:
            out.append("  %-6s %-6s n=%5d  min %.2f  mean %.2f  median %.2f  max %.2f" % (
                key[0], key[1], len(v), 1000 * min(v), 1000 * statistics.mean(v),
                1000 * statistics.median(v), 1000 * max(v)))
    clean = [x for k, v in rtts.items() if k[1] == "clean" for x in v]
    if clean:
        from gl_sender import RTO_MIN
        out.append("RTO floor check: RTO_MIN %.3f s vs largest clean RTT %.4f s -> %s"
                   % (RTO_MIN, max(clean), "floor is above every clean RTT (safe)"
                      if RTO_MIN > max(clean) else "floor is BELOW a clean RTT (not safe)"))
    bad = [r for r in rows if r["result"] != "PASS"]
    out += ["", "TOTAL: %d runs, %d SHA-256 MATCH, %d PASS, %d FAIL" % (
        len(rows), sum(r["sha256"] == "MATCH" for r in rows), len(rows) - len(bad), len(bad))]
    for r in bad:
        out.append("  FAIL: %s" % r)
    return "\n".join(out) + "\n"


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="GhostLink ARQ benchmark")
    ap.add_argument("port")
    ap.add_argument("--sizes", default="1000,4000,16384")
    ap.add_argument("--modes", default=",".join(MODES))
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--csv", default=os.path.join(here, "..", "logs", "5_benchmark.csv"))
    ap.add_argument("--log", default=os.path.join(here, "..", "logs", "5_benchmark.log"))
    ap.add_argument("--fake", action="store_true", help="use the offline FakeBoard (no hardware)")
    args = ap.parse_args()
    args.sizes = [int(x) for x in args.sizes.split(",")]
    args.modes = args.modes.split(",")
    factory = None
    firmware = "FakeBoard (offline)"
    if args.fake:
        import test_offline
        gl_faults.INTERRUPT_PAUSE = 0.3
        factory = lambda port, baud: test_offline.FakeSerial(test_offline.FakeBoard())
    else:
        # BENCH_REQ: which CRC build the board runs and how fast it is
        from gl_sender import GhostLinkPC
        link = GhostLinkPC(args.port)
        try:
            link.drain(0.1)
            b = link.crc_bench()
            firmware = "%s CRC32 build, %d cycles per 64-byte CRC (BENCH_REQ)" % (
                "table" if b["impl"] == 1 else "bitwise", b["cycles"] // b["runs"])
        finally:
            link.close()
    t_start = time.strftime("%d-%m-%Y %H:%M:%S")
    rows, rtts = [], {}
    with open(args.csv, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for size in args.sizes:
            for mode in args.modes:
                for cond in PLAN[mode]:
                    for rep in range(1, args.reps + 1):
                        row, samples = one_run(args.port, mode, size, cond, rep, factory)
                        rows.append(row)
                        rtts.setdefault((mode, "clean" if cond == "clean" else "faulty"), []).extend(samples)
                        w.writerow(row)
                        f.flush()
                        print("%-6s %-12s %5d rep %d: %s s %s B/s retx %s tmo %s %s %s %s" % (
                            mode, cond, size, rep, row.get("time_s"), row.get("throughput_Bps"),
                            row.get("retransmissions"), row.get("timeouts"), row["sha256"],
                            row["result"], row["error"]), flush=True)
    text = summary(rows, rtts, args, t_start, time.strftime("%d-%m-%Y %H:%M:%S"), firmware)
    with open(args.log, "w") as f:
        f.write(text)
    print(text)
    return 0 if all(r["result"] == "PASS" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
