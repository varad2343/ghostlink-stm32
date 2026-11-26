# led_probe.py - measures what the board's status LED really does.
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# Runs real transfers and bad messages while reading the LED PWM register (TIM2_CCR1) every
# ~5 ms through OpenOCD / ST-LINK, prints a timeline and compares the blink counts with
# the protocol. Measurement tool for the report. Needs the real board and OpenOCD, and
# nothing else may use the board. Run: python led_probe.py COM10
"""Measure what the status LED really does.

Reads the LED's PWM register (TIM2_CCR1) live from the chip through the ST-LINK debug
port (OpenOCD) while real transfers run on the serial port, then prints a timeline.
0 = off, 40 = dim (idle), 999 = full brightness.

    python led_probe.py COM10
"""
import os, socket, struct, subprocess, sys, threading, time, winreg

import gl_protocol as gp
from gl_faults import FaultyLink
from gl_file import send_file, test_data
from gl_sender import SendFailed

CCR1 = 0x40000034                       # TIM2 compare register 1 (LED brightness)
NAMES = {0: "off", 40: "dim", 999: "BRIGHT"}


# PATH from the registry, so openocd is found even when this process was started with an
# old PATH (e.g. right after installing OpenOCD).
def full_path():
    parts = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        with winreg.OpenKey(root, key) as k:
            parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
    return ";".join(parts)


# Starts OpenOCD and samples the LED register in a background thread.
class Probe:
    def __init__(self):
        env = dict(os.environ, PATH=full_path())
        self.proc = subprocess.Popen(
            ["openocd", "-f", "interface/stlink.cfg", "-f", "target/stm32g0x.cfg", "-c", "init"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=True)
        # wait for OpenOCD's command port 6666, up to 50 x 0.1 s
        for _ in range(50):
            try:
                self.sock = socket.create_connection(("127.0.0.1", 6666), timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            # for-else: never connected
            raise RuntimeError("OpenOCD did not start")
        self.samples = []          # (time, value)
        self.run = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    # "mdw" = memory display word. OpenOCD terminates messages with 0x1A.
    # Reply looks like "0x40000034: 000003e7", we parse the hex after the colon.
    def _read(self):
        self.sock.sendall(b"mdw 0x%08x\x1a" % CCR1)
        buf = b""
        while not buf.endswith(b"\x1a"):
            buf += self.sock.recv(256)
        return int(buf[:-1].split(b":")[1].split()[0], 16)

    def _loop(self):
        while self.run:
            self.samples.append((time.perf_counter(), self._read()))
            time.sleep(0.005)

    def close(self):
        self.run = False
        self.thread.join()
        self.sock.sendall(b"shutdown\x1a")
        self.proc.wait(timeout=5)


# Samples -> runs of (state, seconds) between t0 and t1, equal consecutive values merged.
# e.g. [("dim", 1.2), ("BRIGHT", 0.3), ("dim", 0.5)]
def timeline(samples, t0, t1):
    """Run-length list of (state, seconds) between two times."""
    runs = []
    for t, v in samples:
        if not t0 <= t <= t1:
            continue
        if runs and runs[-1][0] == v:
            runs[-1][2] = t
        else:
            # value changed: the old run ends when the new value is first seen
            if runs:
                runs[-1][2] = t
            runs.append([v, t, t])
    return [(NAMES.get(v, str(v)), b - a) for v, a, b in runs]


# Wait `settle` s for the pattern to finish, print the timeline, return (short blinks,
# long flashes). Short blink = BRIGHT < 0.4 s, long flash = BRIGHT 0.8..1.2 s.
def show(title, expect, probe, t0, settle):
    time.sleep(settle)
    runs = timeline(probe.samples, t0, time.perf_counter())
    blinks = sum(1 for s, d in runs if s == "BRIGHT" and d < 0.4)
    longs = sum(1 for s, d in runs if s == "BRIGHT" and 0.8 < d < 1.2)
    print("\n" + title)
    print("  expected: " + expect)
    print("  measured: " + ", ".join("%s %.2fs" % r for r in runs))
    print("  short blinks = %d, long flashes = %d" % (blinks, longs))
    return blinks, longs


# LED codes: 1 blink = CRC (NACK 1), 2 = wrong sequence (NACK 6), 3 = too big (NACK 7),
# 4 = bad range (NACK 8), 5 = unknown type (NACK 4). A good file = 1 long flash.
# Returns 0 if all patterns are correct.
def main(port):
    probe = Probe()
    ok = True
    try:
        link = FaultyLink(port)
        link.reset()
        time.sleep(1.5)                      # let earlier codes finish
        t0 = time.perf_counter()
        b, l = show("1. Idle", "dim only", probe, t0, 1.5)
        ok &= (b, l) == (0, 0)

        t0 = time.perf_counter()
        send_file(link, test_data(2000))
        b, l = show("2. Clean file (2000 bytes)", "dim, off gap, 1 long flash, off gap, dim",
                    probe, t0, 3.0)
        ok &= (b, l) == (0, 1)
        link.close()

        # 3: chunk 3 corrupted once -> 1 short blink (CRC), then 1 long flash (file done)
        link = FaultyLink(port, faults={"corruption": {3}})
        t0 = time.perf_counter()
        send_file(link, test_data(2000))
        b, l = show("3. File with one corrupted packet (CRC error)", "1 short blink, then 1 long flash",
                    probe, t0, 4.5)
        ok &= (b, l) == (1, 1)

        link.reset()
        time.sleep(0.8)
        t0 = time.perf_counter()
        # 4: SEQ 15 while the board expects 0 -> NACK 6
        link.exchange(gp.DATA, 15, b"out of order", (gp.ACK,))
        b, l = show("4. Wrong sequence number (NACK 6)", "2 short blinks", probe, t0, 2.5)
        ok &= (b, l) == (2, 0)

        t0 = time.perf_counter()
        # 5: 16385 > 16 KB buffer -> NACK 7
        link.request(gp.FILE_START, gp.file_start_payload(16385))
        b, l = show("5. File too big (NACK 7)", "3 short blinks", probe, t0, 3.0)
        ok &= (b, l) == (3, 0)

        t0 = time.perf_counter()
        # 6: read at offset 60000 with nothing stored -> NACK 8
        link.request(gp.READ_REQ, struct.pack("<HH", 60000, 10))
        b, l = show("6. Bad read range (NACK 8)", "4 short blinks", probe, t0, 3.5)
        ok &= (b, l) == (4, 0)

        t0 = time.perf_counter()
        # 7: unknown message type -> NACK 4
        link.request(0x77)
        b, l = show("7. Unknown message type (NACK 4)", "5 short blinks", probe, t0, 4.0)
        ok &= (b, l) == (5, 0)
        link.close()
    finally:
        probe.close()       # stop OpenOCD even if a test raised
    print("\nLED CHECK: " + ("ALL PATTERNS CORRECT" if ok else "MISMATCH - see above"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "COM10"))
