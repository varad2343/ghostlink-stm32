# ghostlink_app.py - GhostLink Lite desktop app (Tkinter), start it with "Start GhostLink.bat".
# ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
# Pick the COM port and a file (or the built-in test data), tick faults, send, run the
# 7-case demo, press the LED test buttons. PASS = file stored exactly once, read-back copy
# identical, and every corruption counted by the board.
# The transfer runs in a worker thread so the window does not freeze. Tkinter widgets are
# touched from the main thread only: the worker puts messages into a queue and poll_queue()
# reads it every 100 ms.
"""GhostLink Lite monitoring app (Tkinter).

The transfer runs in a worker thread; it sends messages to the GUI through a
queue that is polled every 100 ms (Tkinter widgets are only touched from the
main thread).
"""
import datetime
import queue
import struct
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import serial.tools.list_ports      # lists the COM ports

import gl_protocol as gp
from gl_faults import FAULTS, FaultyLink
from gl_file import run_checked_transfer, sha256, test_data
from gl_sender import GhostLinkPC, SendFailed

# Chunk (0-based, counted from RESET) each fault hits when its box is ticked. Different
# chunks, so in the "all five" case every fault shows up separately in the log.
FAULT_CHUNKS = {"corruption": 3, "loss": 7, "duplicate": 10,
                "ack_loss": 12, "interruption": 15}

# checkbox texts
FAULT_LABELS = {"corruption": "damage a byte", "loss": "lose a packet", "duplicate": "send twice",
                "ack_loss": "ignore the reply", "interruption": "unplug 1.5 s"}

TEST_SIZES = ["100", "1000", "2000", "5000", "16384"]   # 16384 = the largest file the board accepts
CHUNK = 64                                               # bytes of file data per packet

# log lines containing one of these words get this colour (first match wins)
LOG_COLOURS = [("FAIL", "#c00000"), ("FAULT", "#b36b00"), ("NACK", "#b36b00"), ("timeout", "#b36b00"),
               ("PASS", "#007a00"), ("MATCH", "#007a00")]

# demo: 7 cases in order on the same test data, (label, fault names)
DEMO_CASES = [
    ("D0 clean", []),
    ("D1 corruption", ["corruption"]),
    ("D2 loss", ["loss"]),
    ("D3 duplicate", ["duplicate"]),
    ("D4 ACK loss", ["ack_loss"]),
    ("D5 interruption", ["interruption"]),
    ("D6 all five", list(FAULTS)),
]

# "PC counters" box: GhostLinkPC counters plus injected_<fault> (times the fault was applied)
PC_FIELDS = ["sent", "chunks_ok", "retransmissions", "timeouts", "acks_received",
             "nacks_received", "crc_nacks", "ignored_acks", "stale_replies",
             "send_failed"] + ["injected_" + f for f in FAULTS]


# One button per LED error code: (blinks, button text, test name). The number is the
# blink code, not the NACK number:
#   1 = CRC error (NACK 1)        2 = wrong sequence (NACK 6)
#   3 = file too big (NACK 7)     4 = bad read range (NACK 8)
#   5 = unknown message (NACK 4)
LED_TESTS = [(1, "1 blink: CRC error", "crc"), (2, "2 blinks: wrong sequence", "seq"),
             (3, "3 blinks: file too big", "big"), (4, "4 blinks: bad read", "read"),
             (5, "5 blinks: unknown message", "unknown")]

# the board plays one LED code at a time (firmware/led.c): gap + flash + gap
LED_IDLE_HINT = "LD4 status:  dim = ready   |   1 long flash = file received   |   1-5 short blinks = error code"
# Wait after each demo case so the board can finish its LED code.
# LED_DONE_S = long "file received" flash plus gaps, LED_BLINK_S = one short blink
# (the CRC error blink in the corruption cases).
LED_DONE_S = 1.8
LED_BLINK_S = 0.5


# Raised in the worker when the user presses Stop. Not a real error, it unwinds the
# transfer and the finally blocks still close the port.
class StopRequested(Exception):
    pass


class App:
    def __init__(self, root):
        self.root = root
        root.title("GhostLink Lite")
        self.q = queue.Queue()        # worker -> GUI messages (kind, value)
        self.worker = None            # current worker thread or None
        self.stop_flag = threading.Event()   # set by Stop, checked by the worker
        self.port = None              # connected port name
        self.file_data = None
        self.log_lines = []
        self.build()
        self.refresh_ports()
        root.after(100, self.poll_queue)
        # auto-connect if the ST-LINK virtual COM port is listed, after 300 ms so the
        # window appears first. replace("-", "") so "ST-LINK" and "STLink" both match.
        if "stlink" in self.port_var.get().lower().replace("-", ""):
            root.after(300, self.toggle_connect)      # board found: connect without a click

    # ---------------- layout ----------------
    # Layout, top to bottom: port row, file row, ARQ mode, fault checkboxes, LED test
    # buttons, action buttons + progress bar, counter boxes, SHA-256 fields, log.
    def build(self):
        top = ttk.LabelFrame(self.root, text="1. Connection", padding=4)
        top.pack(fill="x", padx=4)
        ttk.Label(top, text="COM port:").pack(side="left")
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(top, textvariable=self.port_var, width=30, state="readonly")
        self.port_box.pack(side="left", padx=4)
        ttk.Button(top, text="Refresh", command=self.refresh_ports).pack(side="left")
        self.connect_btn = ttk.Button(top, text="Connect", command=self.toggle_connect)
        self.connect_btn.pack(side="left", padx=4)
        self.status = tk.Label(top, text="Disconnected", bg="grey", fg="white", width=14)
        self.status.pack(side="left", padx=4)

        frow = ttk.LabelFrame(self.root, text="2. Data (1 to 16384 bytes)", padding=4)
        frow.pack(fill="x", padx=4)
        ttk.Button(frow, text="Browse file...", command=self.browse).pack(side="left")
        ttk.Label(frow, text="   Test data size:").pack(side="left")
        self.size_var = tk.StringVar(value="2000")
        ttk.Combobox(frow, textvariable=self.size_var, width=7, state="readonly",
                     values=TEST_SIZES).pack(side="left", padx=4)
        ttk.Button(frow, text="Use test data", command=self.use_test_data).pack(side="left")
        self.file_label = ttk.Label(frow, text="")
        self.file_label.pack(side="left", padx=4)

        # ARQ mode: Stop-and-Wait (default) or Go-Back-N with window W, fixed 0.3 s or
        # adaptive timeout. The worker reads the plain attributes arq_window / arq_adaptive
        # (set on the GUI thread), never the Tk variables.
        self.arq_window, self.arq_adaptive = 1, False
        mrow = ttk.Frame(self.root, padding=(4, 0))
        mrow.pack(fill="x", padx=4)
        ttk.Label(mrow, text="ARQ mode:").pack(side="left")
        self.mode_var = tk.StringVar(value="Stop-and-Wait")
        self.adapt_var = tk.BooleanVar(value=False)
        mode_box = ttk.Combobox(mrow, textvariable=self.mode_var, width=14, state="readonly",
                                values=["Stop-and-Wait", "GBN W=2", "GBN W=4", "GBN W=8"])
        mode_box.pack(side="left", padx=4)
        mode_box.bind("<<ComboboxSelected>>", lambda e: self.set_arq())
        ttk.Checkbutton(mrow, text="adaptive timeout (RTT based)", variable=self.adapt_var,
                        command=self.set_arq).pack(side="left", padx=4)

        # one checkbox per fault, injected at its chunk in FAULT_CHUNKS
        fault_row = ttk.LabelFrame(self.root, padding=4,
                                   text="3. Fault injection (optional, first attempt of the chunk only)")
        fault_row.pack(fill="x", padx=4)
        self.fault_vars = {}
        for name in FAULTS:
            var = tk.BooleanVar()
            self.fault_vars[name] = var
            ttk.Checkbutton(fault_row, text="%s @ chunk %d" % (FAULT_LABELS[name], FAULT_CHUNKS[name]),
                            variable=var).pack(side="left", padx=4)

        led_row = ttk.LabelFrame(self.root, padding=4,
                                 text="LED error code test (LD4)")
        led_row.pack(fill="x", padx=4)
        led_buttons = ttk.Frame(led_row)
        led_buttons.pack(anchor="w")
        self.action_btns = []
        # b=blinks, n=name bind the loop values now, otherwise every button would use the last row
        for blinks, text, name in LED_TESTS:
            b = ttk.Button(led_buttons, text=text,
                           command=lambda b=blinks, n=name: self.led_test(b, n))
            b.pack(side="left", padx=2)
            self.action_btns.append(b)
        self.hint = tk.StringVar(value=LED_IDLE_HINT)
        ttk.Label(led_row, textvariable=self.hint, foreground="#006400").pack(anchor="w", pady=(4, 0))

        brow = ttk.LabelFrame(self.root, text="4. Transfer", padding=4)
        brow.pack(fill="x", padx=4)
        self.send_btn = ttk.Button(brow, text="Send file", command=self.send_file)
        self.send_btn.pack(side="left")
        self.demo_btn = ttk.Button(brow, text="Run demo", command=self.run_demo)
        self.demo_btn.pack(side="left", padx=4)
        # greyed out while a worker runs (poll_queue)
        self.action_btns += [self.send_btn, self.demo_btn, self.connect_btn]
        ttk.Button(brow, text="Stop", command=self.stop).pack(side="left")
        ttk.Button(brow, text="Export log", command=self.export_log).pack(side="left", padx=4)
        self.progress = ttk.Progressbar(brow, length=250, maximum=1)
        self.progress.pack(side="left", padx=8)

        counters = ttk.Frame(self.root, padding=4)
        counters.pack(fill="x")
        # left = PC side, right = STM32 side (from STATS)
        self.pc_vars = self.counter_box(counters, "PC counters", PC_FIELDS)
        self.stm_vars = self.counter_box(counters, "STM32 counters",
                                         gp.STATS_FIELDS)

        # same SHA-256 for the sent and the read-back file = stored without a changed bit
        hashes = ttk.LabelFrame(self.root, text="Integrity check (SHA-256)", padding=4)
        hashes.pack(fill="x", padx=4)
        self.sha_orig = tk.StringVar()
        self.sha_recon = tk.StringVar()
        ttk.Label(hashes, text="Sent:").grid(row=0, column=0, sticky="w")
        ttk.Label(hashes, textvariable=self.sha_orig, font=("Consolas", 9)).grid(row=0, column=1, sticky="w")
        ttk.Label(hashes, text="Read back:").grid(row=1, column=0, sticky="w")
        ttk.Label(hashes, textvariable=self.sha_recon, font=("Consolas", 9)).grid(row=1, column=1, sticky="w")
        self.match_label = tk.Label(hashes, text="", width=22, font=("Segoe UI", 11, "bold"))
        self.match_label.grid(row=0, column=2, rowspan=2, padx=8)

        logf = ttk.LabelFrame(self.root, text="Log", padding=4)
        logf.pack(fill="both", expand=True, padx=4, pady=4)
        self.log_text = tk.Text(logf, height=14, font=("Consolas", 9))
        scroll = ttk.Scrollbar(logf, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        for tag, colour in LOG_COLOURS:
            self.log_text.tag_configure(tag, foreground=colour)
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    # Titled box with one "name: value" row per field. Returns {name: StringVar}.
    def counter_box(self, parent, title, fields):
        box = ttk.LabelFrame(parent, text=title, padding=4)
        box.pack(side="left", fill="both", expand=True, padx=2)
        variables = {}
        for i, name in enumerate(fields):
            var = tk.StringVar(value="-")
            variables[name] = var
            # 9 rows per column
            ttk.Label(box, text=name + ":").grid(row=i % 9, column=(i // 9) * 2, sticky="w")
            ttk.Label(box, textvariable=var, width=12).grid(row=i % 9, column=(i // 9) * 2 + 1, sticky="w")
        return variables

    # ---------------- helpers (main thread) ----------------
    # Time-stamped line in the log window and in log_lines (for the export). Main thread
    # only, the worker uses wlog(). [:-3] cuts microseconds to milliseconds.
    def log(self, text):
        line = "%s  %s" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], text)
        self.log_lines.append(line)
        tags = [tag for tag, _ in LOG_COLOURS if tag in text][:1]     # colour the line by its key word
        self.log_text.insert("end", line + "\n", tags)
        self.log_text.see("end")

    # fill the port list, prefer the ST-LINK port
    def refresh_ports(self):
        ports = list(serial.tools.list_ports.comports())
        names = ["%s - %s" % (p.device, p.description) for p in ports]
        self.port_box["values"] = names
        preferred = [n for n in names if "stlink" in n.lower().replace("-", "")]
        if preferred:
            self.port_var.set(preferred[0])
        elif names:
            self.port_var.set(names[0])

    # True while a worker thread is running
    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    # Connect / Disconnect. Connecting runs in a worker, the STATS test can take up to
    # 6 x 0.3 s.
    def toggle_connect(self):
        if self.busy():
            return
        # connected already -> Disconnect. No port stays open between actions (each action
        # opens its own link), so only the port name is forgotten.
        if self.port:
            self.port = None
            self.connect_btn.config(text="Connect")
            self.status.config(text="Disconnected", bg="grey")
            self.log("Disconnected")
            return
        if not self.port_var.get():
            messagebox.showerror("GhostLink", "No COM port selected")
            return
        # box text is "COM10 - description", keep "COM10"
        port = self.port_var.get().split(" - ")[0]
        self.start_worker(self.connect_worker, port)

    # Pick any file. The board holds 16 KB, a bigger or empty file is refused, we only warn.
    def browse(self):
        path = filedialog.askopenfilename()
        if not path:
            return
        with open(path, "rb") as f:
            data = f.read()
        if len(data) == 0 or len(data) > gp.MAX_FILE_SIZE:
            self.log("Note: file is %d bytes; the board accepts 1..%d (it will refuse)"
                     % (len(data), gp.MAX_FILE_SIZE))
        self.file_data = data
        self.file_label.config(text="%s (%d bytes)" % (path, len(data)))

    # built-in test data of the selected size, same bytes every time
    def use_test_data(self):
        size = int(self.size_var.get())
        self.file_data = test_data(size)
        self.file_label.config(text="built-in test data (%d bytes = %d chunks)" % (size, -(-size // CHUNK)))

    # ticked faults as {"corruption": {3}, ...}
    def chosen_faults(self):
        return {n: {FAULT_CHUNKS[n]} for n, v in self.fault_vars.items() if v.get()}

    # "Send file": starts a worker, the hint line says what the LED should do
    def send_file(self):
        if self.ready():
            faults = self.chosen_faults()
            chunks = -(-len(self.file_data) // CHUNK)           # round up
            for name in faults:
                if FAULT_CHUNKS[name] >= chunks:
                    self.log("Note: %s will NOT happen - it hits chunk %d but this file has only %d chunks "
                             "(use at least %d bytes)" % (name, FAULT_CHUNKS[name], chunks,
                                                          FAULT_CHUNKS[name] * CHUNK + 1))
            self.hint.set("LD4 expected:  %s1 long flash"
                          % ("1 short blink (CRC error) + " if "corruption" in faults else ""))
            self.start_worker(self.transfer_worker, self.file_data, faults)

    # "Run demo": the 7 DEMO_CASES in a worker
    def run_demo(self):
        if self.ready():
            self.hint.set("LD4 expected:  1 long flash per case; "
                          "1 short blink in D1 and D6 (CRC error)")
            self.start_worker(self.demo_worker, test_data(2000))

    # LED buttons: send one bad message so the board shows that error code
    def led_test(self, blinks, name):
        if self.ready():
            self.hint.set("LD4 expected:  %d short blink%s" % (blinks, "" if blinks == 1 else "s"))
            self.start_worker(self.led_test_worker, blinks, name)

    # Before any action: no worker running, connected, a file chosen (else test data).
    def ready(self):
        if self.busy():
            return False
        if not self.port:
            messagebox.showerror("GhostLink", "Connect first")
            return False
        if self.file_data is None:
            self.use_test_data()
        return True

    # A thread can't be killed safely, so Stop only sets a flag, progress_cb checks it
    # after every chunk and raises StopRequested.
    def stop(self):
        if self.busy():
            self.stop_flag.set()
            self.log("Stop requested (takes effect after the current chunk)")

    def export_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            initialfile="ghostlink_log.txt")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.log_lines) + "\n")
            self.log("Log exported to %s" % path)

    # daemon=True so the thread dies with the window
    def start_worker(self, target, *args):
        self.stop_flag.clear()
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    # ---------------- queue handling ----------------
    # Every 100 ms on the main thread: read all waiting worker messages and update the
    # widgets. The only place where worker results reach the window.
    def poll_queue(self):
        try:
            while True:
                # raises queue.Empty when nothing is left
                kind, value = self.q.get_nowait()
                if kind == "log":
                    self.log(value)
                # connect test worked
                elif kind == "connected":
                    self.port = value
                    self.connect_btn.config(text="Disconnect")
                    self.status.config(text="Connected", bg="green")
                elif kind == "connect_failed":
                    self.status.config(text="No answer", bg="red")
                elif kind == "progress":
                    done, total = value
                    self.progress.config(maximum=total, value=done)
                # PC-side counters, missing ones show 0
                elif kind == "pc":
                    for name, var in self.pc_vars.items():
                        var.set(str(value.get(name, 0)))
                # STM32-side counters (STATS difference of this transfer)
                elif kind == "stm":
                    for name, var in self.stm_vars.items():
                        v = value[name]
                        # data_crc in hex
                        var.set("0x%08X" % v if name == "data_crc" else str(v))
                # MATCH/MISMATCH only when the reconstructed hash exists (empty = just started)
                elif kind == "failed":
                    self.match_label.config(text="FAILED - see the log", fg="white", bg="red")
                elif kind == "hash":
                    orig, recon = value
                    self.sha_orig.set(orig)
                    self.sha_recon.set(recon)
                    if recon:
                        ok = orig == recon
                        self.match_label.config(text="MATCH - file is identical" if ok else "MISMATCH - file differs",
                                                fg="white", bg="green" if ok else "red")
                    else:
                        self.match_label.config(text="", bg=self.root.cget("bg"))
        # queue empty, normal
        except queue.Empty:
            pass
        # buttons are greyed out while a transfer or test is running
        for b in self.action_btns:
            b.config(state="disabled" if self.busy() else "normal")
        self.root.after(100, self.poll_queue)

    # ---------------- worker thread code ----------------
    # log from the worker: queue only, never a widget
    def wlog(self, text):
        self.q.put(("log", text))

    # Open the port, ask for STATS, report. The link is closed again at once.
    def connect_worker(self, port):
        link = None
        try:
            link = GhostLinkPC(port)
            stats = link.get_stats()
            self.wlog("Connected to %s, STM32 answered STATS (frames_ok=%d)"
                      % (port, stats["frames_ok"]))
            self.q.put(("connected", port))
        except Exception as e:
            self.wlog("Connect to %s failed: %s" % (port, e))
            self.q.put(("connect_failed", None))
        finally:
            if link:
                link.close()

    # called after every chunk in the worker: progress to the window, check Stop
    def progress_cb(self, done, total):
        self.q.put(("progress", (done, total)))
        if self.stop_flag.is_set():
            raise StopRequested()

    # copy the ARQ mode controls into plain attributes (GUI thread)
    def set_arq(self):
        mode = self.mode_var.get()
        self.arq_window = int(mode.split("=")[1]) if "=" in mode else 1
        self.arq_adaptive = bool(self.adapt_var.get())

    # One real transfer with readback on a new FaultyLink, results go to the window.
    # True = PASS. Used by "Send file" and every demo case.
    def one_transfer(self, label, data, faults):
        """One real transfer with readback on a new FaultyLink. Returns pass/fail."""
        # original hash now, clear the reconstructed one
        self.q.put(("hash", (sha256(data), "")))
        # fresh link per transfer, no faults = normal link
        link = FaultyLink(self.port, faults=faults, log=self.wlog,
                          window=self.arq_window, adaptive=self.arq_adaptive)
        try:
            self.wlog("%s: W=%d %s timeout" % (label, self.arq_window,
                      "adaptive" if self.arq_adaptive else "fixed 0.3 s"))
            self.wlog("%s: %d bytes, faults=%s" % (label, len(data),
                      ", ".join("%s@%s" % (k, sorted(v)) for k, v in faults.items()) or "none"))
            r = run_checked_transfer(link, data, self.progress_cb)
        # Stop pressed, pass it up so the caller ends too
        except StopRequested:
            self.wlog("%s: stopped by user" % label)
            raise
        # SendFailed = protocol gave up (no ACK after 6 attempts or a non-CRC NACK),
        # OSError = serial problem. Report FAIL but still show the PC counters.
        except (SendFailed, OSError) as e:
            self.wlog("%s: FAILED - %s" % (label, e))
            self.q.put(("failed", None))
            self.publish_pc(link)
            return False
        finally:
            link.close()
        self.publish_pc(link)
        self.q.put(("stm", r["diff"]))
        self.q.put(("hash", (r["sha_original"], r["sha_reconstructed"])))
        self.wlog("%s: %d chunks in %.2f s (%.0f B/s); stored %d chunks / %d bytes, "
                  "data CRC STM32 0x%08X vs PC 0x%08X"
                  % (label, r["chunks"], r["elapsed"], r["throughput"],
                     r["stats"]["stored_chunks"], r["stats"]["stored_bytes"],
                     r["stats"]["data_crc"], r["pc_crc"]))
        self.wlog("%s: STM32 crc_errors +%d, PC corrupted %d; duplicates +%d; SHA-256 %s"
                  % (label, r["diff"]["crc_errors"], r["corrupted"], r["diff"]["duplicates"],
                     "MATCH" if r["match"] else "MISMATCH"))
        self.wlog("%s: %s" % (label, "PASS" if r["passed"] else "FAIL"))
        # all three checks, see gl_file.run_checked_transfer
        return r["passed"]

    def publish_pc(self, link):
        values = dict(link.counters)
        for name in FAULTS:
            values["injected_" + name] = link.injected[name]
        self.q.put(("pc", values))

    # "Send file" worker, every error goes to the log so the thread never dies silently
    def transfer_worker(self, data, faults):
        try:
            self.one_transfer("Send file", data, faults)
        except StopRequested:
            pass
        except Exception as e:
            self.wlog("Error: %s" % e)

    def led_test_worker(self, blinks, name):
        """Send one message the board must reject, so LD4 plays that error code."""
        # CRC test: first attempt of chunk 0 is corrupted on purpose
        faults = {"corruption": {0}} if name == "crc" else {}
        link = FaultyLink(self.port, faults=faults, log=self.wlog)
        try:
            # board expects SEQ 0
            link.reset()
            if name == "crc":
                # NACK 1, then the PC resends the good frame and the board accepts it
                link.send_data(b"corrupted on the first attempt")
                self.wlog("LED test: board sent NACK 1 (CRC), then accepted the resend")
            else:
                if name == "seq":
                    # SEQ 15 while the board expects 0 -> NACK 6. exchange() returns the NACK instead of raising.
                    pkt = link.exchange(gp.DATA, 15, b"out of order", (gp.ACK,))
                elif name == "big":
                    # 16385 bytes > 16384 buffer -> NACK 7
                    pkt = link.request(gp.FILE_START, gp.file_start_payload(16385))
                elif name == "read":
                    # offset 60000, nothing stored -> NACK 8
                    pkt = link.request(gp.READ_REQ, struct.pack("<HH", 60000, 10))
                else:
                    # 0x77 is not a known type -> NACK 4
                    pkt = link.request(0x77)
                self.wlog("LED test: board answered NACK %s" % pkt.nack_reason)
            self.wlog("LED test: LD4 code = %d short blink(s)" % blinks)
        except Exception as e:
            self.wlog("LED test failed: %s" % e)
        finally:
            link.close()

    # "Run demo": the 7 cases one after the other, summary at the end
    def demo_worker(self, data):
        results = []
        try:
            for label, names in DEMO_CASES:
                faults = {n: {FAULT_CHUNKS[n]} for n in names}
                results.append((label, self.one_transfer(label, data, faults)))
                # The board plays one LED code at a time, so wait until it is done or the
                # LED codes queue up and drift away from the log. Covers the long flash
                # (LED_DONE_S) and, with corruption, the extra short blink and its gaps.
                wait = LED_DONE_S + (0.8 + LED_BLINK_S if "corruption" in names else 0)
                # wait(t) returns True as soon as Stop is pressed, so Stop works during the wait
                if self.stop_flag.wait(wait):
                    raise StopRequested()
        except StopRequested:
            self.wlog("Demo stopped")
        except Exception as e:
            self.wlog("Error: %s" % e)
        self.wlog("Demo summary: " + ", ".join("%s %s" % (l, "PASS" if ok else "FAIL")
                                               for l, ok in results))
        passed = sum(ok for _, ok in results)
        self.wlog("Demo result: %d/%d cases passed" % (passed, len(DEMO_CASES)))


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
