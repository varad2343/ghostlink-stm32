import pandas as pd
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

FIG = 'C:/Users/Asus/Desktop/ESD/report/ieee/figures/'
OUTP = 'C:/Users/Asus/Desktop/ESD/report/ieee/esd_45_24_40_ieee.docx'
d = pd.read_csv('C:/Users/Asus/Desktop/ESD/logs/5_benchmark.csv')
CONDS = ['clean', 'corruption', 'loss', 'duplicate', 'ack_loss', 'interruption', 'all5']
CN = {'clean': 'Clean', 'corruption': 'Corruption', 'loss': 'Loss', 'duplicate': 'Duplicate',
      'ack_loss': 'ACK loss', 'interruption': 'Interruption', 'all5': 'All five'}
SIZES = [1000, 4000, 16384]

def stat(m, s, c, col):
    x = d[(d['mode'] == m) & (d['size'] == s) & (d['condition'] == c)][col]
    assert len(x) == 5, (m, s, c, len(x))
    return x.mean(), x.std()

doc = Document()
st = doc.styles['Normal']
st.font.name = 'Times New Roman'; st.font.size = Pt(10)
st.element.rPr.rFonts.set(qn('w:eastAsia'), 'Times New Roman')
pf = st.paragraph_format; pf.space_before = Pt(0); pf.space_after = Pt(0); pf.line_spacing = 1.0

sec = doc.sections[0]
sec.page_width = Inches(8.5); sec.page_height = Inches(11)
sec.top_margin = Inches(0.75); sec.bottom_margin = Inches(1.0)
sec.left_margin = Inches(0.625); sec.right_margin = Inches(0.625)

def set_cols(section, n, space=0.25):
    sp = section._sectPr
    for c in sp.findall(qn('w:cols')): sp.remove(c)
    cols = OxmlElement('w:cols'); cols.set(qn('w:num'), str(n)); cols.set(qn('w:space'), str(int(space * 1440)))
    sp.append(cols)

def para(text='', size=10, align=WD_ALIGN_PARAGRAPH.JUSTIFY, bold=False, italic=False, indent=True,
         after=0, before=0, keep=False):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.first_line_indent = Inches(0.125) if indent else None
    p.paragraph_format.space_after = Pt(after); p.paragraph_format.space_before = Pt(before)
    if keep: p.paragraph_format.keep_with_next = True
    if text: rich(p, text, size, bold, italic)
    return p

def rich(p, text, size=10, bold=False, italic=False):
    # *italic* segments
    parts = text.split('*')
    for i, t in enumerate(parts):
        if not t: continue
        r = p.add_run(t); r.font.size = Pt(size); r.bold = bold; r.italic = italic or (i % 2 == 1)
        r.font.name = 'Times New Roman'
    return p

ROM = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI']
hcount = [0]
def h1(t, numbered=True):
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(8); p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    if numbered:
        hcount[0] += 1; t = ROM[hcount[0] - 1] + '. ' + t
    r = p.add_run(t); r.font.size = Pt(10); r.font.small_caps = True
def h2(t):
    p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(4); p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(t); r.italic = True; r.font.size = Pt(10)

eqn = [0]
def eq(text):
    eqn[0] += 1
    p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(3); p.paragraph_format.space_after = Pt(3)
    ts = p.paragraph_format.tab_stops
    ts.add_tab_stop(Inches(1.6), WD_TAB_ALIGNMENT.CENTER); ts.add_tab_stop(Inches(3.25), WD_TAB_ALIGNMENT.RIGHT)
    r = p.add_run('\t' + text); r.italic = True; r.font.size = Pt(10)
    r2 = p.add_run('\t(%d)' % eqn[0]); r2.font.size = Pt(10)

fign = [0]
def fig(path, cap, width=3.3):
    fign[0] += 1
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4); p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(FIG + path, width=Inches(width))
    c = doc.add_paragraph(); c.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY; c.paragraph_format.space_after = Pt(6)
    c.paragraph_format.space_before = Pt(2)
    r = c.add_run('Fig. %d.  ' % fign[0]); r.font.size = Pt(8)
    r = c.add_run(cap); r.font.size = Pt(8)

tabn = [0]
def borders(tbl):
    tblPr = tbl._tbl.tblPr
    b = OxmlElement('w:tblBorders')
    for e in ('top', 'bottom', 'insideH', 'left', 'right', 'insideV'):
        el = OxmlElement('w:' + e)
        if e in ('top', 'bottom', 'insideH', 'insideV', 'left', 'right'):
            el.set(qn('w:val'), 'single'); el.set(qn('w:sz'), '4'); el.set(qn('w:color'), '000000')
        b.append(el)
    tblPr.append(b)
def table(title, rows, widths=None, size=7, header_rows=1):
    tabn[0] += 1
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.keep_with_next = True
    r = p.add_run('TABLE ' + ROM[tabn[0] - 1]); r.font.size = Pt(8)
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(title); r.font.size = Pt(8); r.font.small_caps = True
    t = doc.add_table(rows=len(rows), cols=len(rows[0])); t.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders(t); t.autofit = False
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            cell = t.cell(i, j); cell.text = ''
            cp = cell.paragraphs[0]; cp.alignment = WD_ALIGN_PARAGRAPH.CENTER if j > 0 else WD_ALIGN_PARAGRAPH.LEFT
            rr = cp.add_run(str(v)); rr.font.size = Pt(size); rr.bold = i < header_rows
            if widths: cell.width = Inches(widths[j])
            if i < len(rows) - 1: cp.paragraph_format.keep_with_next = True
    # cell margins small
    tblPr = t._tbl.tblPr; m = OxmlElement('w:tblCellMar')
    for side in ('left', 'right'):
        e = OxmlElement('w:' + side); e.set(qn('w:w'), '40'); e.set(qn('w:type'), 'dxa'); m.append(e)
    tblPr.append(m)
    sp = doc.add_paragraph(); sp.paragraph_format.space_after = Pt(4)
    return t

# ---------------- title block ----------------
p = para('STM32-Based Fault-Tolerant UART Communication and Data Integrity System', 24,
         WD_ALIGN_PARAGRAPH.CENTER, indent=False, after=10)
authors = [('Varad Bhoir', 'Roll No. 45'), ('Ubaid Tukdi', 'Roll No. 40'), ('Sammyag Solanki', 'Roll No. 24'), ('Prof. Shailesh Kulkarni', 'Project Guide')]
t = doc.add_table(rows=1, cols=4); t.alignment = WD_TABLE_ALIGNMENT.CENTER
for j, (n, r_) in enumerate(authors):
    c = t.cell(0, j); c.width = Inches(1.8); cp = c.paragraphs[0]; cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rr = cp.add_run(n); rr.font.size = Pt(11)
    for line in (r_, 'Dept. of Electronics and Telecommunication Engg.', 'Vishwakarma Institute of Technology', 'Pune, India'):
        q = c.add_paragraph(); q.alignment = WD_ALIGN_PARAGRAPH.CENTER
        rr = q.add_run(line); rr.font.size = Pt(9); rr.italic = line.startswith('Dept') or line.startswith('Vish')
p = para('', indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, before=6, after=10)
rich(p, 'Course ET3289, Batch F', 9)

sec2 = doc.add_section(WD_SECTION.CONTINUOUS); set_cols(sec2, 2)

# ---------------- abstract ----------------
def abstract_par(label, text):
    p = para('', indent=True, after=4)
    r = p.add_run(label); r.bold = True; r.italic = True; r.font.size = Pt(9)
    r = p.add_run(text); r.bold = True; r.font.size = Pt(9)
abstract_par('Abstract\u2014',
 'This paper describes the design, implementation and evaluation of a reliable file-transfer link between a PC and an '
 'STM32G0B1RE microcontroller over a 115200 baud UART. The link uses a framed protocol with a CRC-32 check, sequence '
 'numbers, ACK/NACK replies and a 16 KB receive buffer on a bare-metal firmware. A Stop-and-Wait baseline with a fixed '
 '0.3 s timeout is compared with an optimized configuration that applies three known techniques: Go-Back-N with a '
 'window of up to eight frames, an adaptive retransmission timeout based on the Jacobson/Karels estimator with Karn\'s '
 'rule, and a table-driven CRC-32. A scripted benchmark of 270 hardware runs (three file sizes, seven link conditions, '
 'five repetitions) with PC-side fault injection gave a SHA-256 match on all 270 files and no ring-buffer drops or UART '
 'overruns. On a clean link the optimized mode moved a 16384-byte file in 1.689 s (9699 B/s), against 2.299 s (7126 B/s) '
 'for the baseline, which is within 0.1% of the 9701 B/s framing limit. The table CRC took about 994 CPU cycles (62.1 us) '
 'per 64-byte payload on the chip, against about 5242 cycles (327.6 us) for the bitwise version, an 81.0% reduction for '
 '1040 B of extra flash. The window size had no measurable effect on a clean link, and a 1.5 s port interruption '
 'dominated the faulty runs.')
p = para('', indent=True, after=6)
r = p.add_run('Index Terms\u2014'); r.bold = True; r.italic = True; r.font.size = Pt(9)
r = p.add_run('UART communication, STM32, Go-Back-N ARQ, sliding window protocol, adaptive timeout, round-trip time, '
              'CRC-32, fault tolerance, embedded systems, data integrity.'); r.bold = True; r.font.size = Pt(9)

# ---------------- I Introduction ----------------
h1('Introduction')
para('A universal asynchronous receiver-transmitter (UART) is the simplest serial link on most microcontrollers, and it '
     'is often used to move configuration data, logs or firmware images between a PC and an embedded board. The UART '
     'itself offers no error detection beyond an optional parity bit, no acknowledgement and no recovery. A single '
     'flipped bit, a dropped byte, or a host program that briefly loses its port can silently corrupt a transferred file.')
para('Automatic repeat request (ARQ) protocols solve this problem in data-link and transport layers [1], [14]: the sender '
     'attaches a check value, the receiver acknowledges good frames, and the sender retransmits after a negative '
     'acknowledgement or a timeout. These methods are well understood in networking, but student and hobby UART links '
     'often stop at a checksum, and published network results do not directly show how such techniques behave on a '
     'small Cortex-M0+ core with a fixed USB virtual COM port path and no operating system.')
para('This work is a course project. Its contributions are not new algorithms; they are the design, implementation and '
     'measured evaluation of known techniques within one complete system:')
for b in ('a bare-metal STM32 receiver with a framed protocol, CRC-32, sequence checking, statistics counters and an LED '
          'error code, plus a PC sender, GUI and fault injector;',
          'a Stop-and-Wait baseline and an optimized configuration that adds Go-Back-N [1], an adaptive retransmission '
          'timeout [2]-[4] and a table-driven CRC [5];',
          'a reproducible benchmark of 270 hardware runs, an on-chip CRC timing experiment, and regression tests, with all '
          'reported numbers taken from the generated logs.'):
    p = para('\u2022  ' + b, indent=False)
    p.paragraph_format.left_indent = Inches(0.15)
para('Section II reviews related work, Section III analyses the baseline, Sections IV and V describe the architecture and '
     'the optimizations, Section VI gives the experimental setup, Section VII the results and Section VIII the limitations.')

# ---------------- II Related work ----------------
h1('Related Work')
para('Lin, Costello and Miller [1] classified ARQ schemes into Stop-and-Wait, Go-Back-N and Selective Repeat and analysed '
     'their throughput as a function of error rate and round-trip delay. Textbook treatments of sliding windows and '
     'timers at the data-link layer follow the same structure [14]. Stop-and-Wait wastes the link while the sender waits '
     'for each acknowledgement; Go-Back-N keeps up to W frames in flight and resends from the oldest unacknowledged frame '
     'after an error.')
para('The choice of a retransmission timeout is a separate problem. Jacobson [2] proposed estimating both the smoothed '
     'round-trip time (RTT) and its mean deviation, with exponential back-off after a timeout. Karn and Partridge [3] '
     'showed that RTT samples from retransmitted segments are ambiguous and must be discarded. RFC 6298 [4] standardised '
     'these rules for TCP with gains of 1/8 and 1/4, a factor of four on the deviation, and lower and upper bounds.')
para('Cyclic redundancy checks follow from the theory of cyclic codes [6]. The 32-bit polynomial 0x04C11DB7 is the frame '
     'check sequence of IEEE 802.3 [15]. Koopman [7] and Koopman and Chakravarty [8] evaluated the Hamming distance of '
     'CRC polynomials for different data lengths and showed that the choice should depend on message size; RFC 3385 [16] '
     'discusses CRC-32 against CRC-32C for transport protocols. Sarwate [5] described the byte-wise table method that '
     'replaces eight shift steps per byte with one lookup in a 256-entry table. End-to-end integrity of a whole file can '
     'be checked with a cryptographic hash such as SHA-256 [9]. Software-implemented fault injection, in which a layer of '
     'the system deliberately corrupts or drops messages, is a common way to test such recovery paths [13].')
para('The hardware used here is described in the ST reference manual [10], board manual [11] and datasheet [12]. The '
     'present work applies the above techniques together on this platform and measures them; it does not claim a new '
     'protocol.')

# ---------------- III Existing system ----------------
h1('Existing System and Problem Analysis')
para('The starting point was a working Stop-and-Wait link. Each DATA frame carried up to 64 payload bytes, and the PC '
     'waited for an ACK before sending the next frame. If no reply arrived within a fixed 0.3 s, the frame was resent, up '
     'to six attempts. The firmware used a 256-byte receive ring buffer and a bitwise CRC-32; its image had 2720 B of text '
     'and 16836 B of bss.')
para('Three limits follow from this design. First, the link is idle while each ACK is in flight, so the clean-link '
     'throughput stays below the framing limit (73.5% of it at 16384 B in Table IV). Second, the fixed 0.3 s timeout is '
     'about two orders of magnitude larger than the measured Stop-and-Wait RTT (mean 3.30 ms), so every lost frame or '
     'lost ACK costs about 0.3 s of idle time. Third, the bitwise CRC needs eight conditional shift steps per byte, which uses CPU time on every received frame. A further constraint '
     'appears once several frames are sent back to back: a 256-byte ring cannot hold eight frames of 76 bytes while the '
     'main loop is busy, so the buffer size must grow with the window.')

# ---------------- IV Architecture ----------------
h1('Proposed System Architecture')
para('Fig. 1 shows the system. A Python application on the PC (GUI, command-line benchmark and test scripts) opens the '
     'ST-LINK virtual COM port of a NUCLEO-G0B1RE board [11]. On the board, USART2 runs at 115200 baud, 8N1. A receive '
     'interrupt copies every byte into a 1024-byte ring buffer, and a bare-metal super-loop (no HAL, no RTOS) parses '
     'frames, checks the CRC, applies the sequence rules, stores file data in a 16 KB buffer and sends ACK or NACK replies. '
     'SysTick gives a 1 ms time base, and TIM2 channel 1 drives the user LED by PWM to show status and NACK codes. '
     'Table I lists the configuration.')
fig('fig1_architecture.png', 'System architecture. The PC sender writes frames over USB to the ST-LINK virtual COM port, '
    'which is wired to USART2 of the STM32G0B1RE.')
table('Hardware and Software Configuration', [
    ['Item', 'Value'],
    ['Board / MCU', 'NUCLEO-G0B1RE, STM32G0B1RE, Arm Cortex-M0+'],
    ['Clock', '16 MHz HSI16 (no PLL)'],
    ['UART', 'USART2, 115200 baud, 8N1, ST-LINK VCP'],
    ['RX path', 'RXNE interrupt -> 1024 B ring buffer'],
    ['Timers', 'SysTick 1 ms; TIM2 CH1 PWM (LED)'],
    ['Firmware', 'Bare-metal C, super-loop, no HAL'],
    ['File buffer', '16384 B (max. file size)'],
    ['PC software', 'Python 3, pyserial; GUI, benchmark.py'],
    ['Integrity', 'CRC-32 per frame; SHA-256 per file [9]'],
], widths=[0.95, 2.25])
para('Every message uses the frame in (1): a two-byte preamble, a six-byte header, up to 64 payload bytes and a '
     'little-endian CRC-32 computed over header and payload.')
eq('A5 5A|VER|TYPE|SEQ(2)|LEN(2)|payload|CRC32')
para('Frame types are DATA (0x01), ACK (0x02), NACK (0x03), STATS_REQ/RSP (0x10/0x11), RESET (0x20), FILE_START (0x30), '
     'READ_REQ/RSP (0x40/0x41) and, added for this work, BENCH_REQ/RSP (0x50/0x51). A NACK carries one reason byte: '
     '1 = CRC error, 4 = unknown type, 6 = wrong sequence number, 7 = file too large, 8 = bad range. A frame with a '
     'length above 64 is treated as invalid and the parser resynchronises on the next preamble. A full frame is '
     '2 + 6 + 64 + 4 = 76 bytes.')
para('Mode selection is split between run time and build time. The ARQ window W and the adaptive timeout are run-time '
     'options: W is sent as the optional one-byte payload of RESET (no payload, 0 or 1 selects Stop-and-Wait, which '
     'remains the default), and the adaptive RTO is a PC-side setting chosen in the application by a drop-down and a '
     'check box, or by benchmark flags. The CRC implementation is a compile-time build option: the table build is the '
     'default firmware, and the bitwise version is produced with the -CrcBitwise switch of build.ps1. No single run-time '
     'switch changes the CRC.')

# ---------------- V Optimization ----------------
h1('Optimization Techniques')
h2('A. Go-Back-N Sliding Window')
para('The sender keeps three indices over the list of chunks: *base* (oldest unacknowledged frame), *next* (next frame to '
     'write) and the window W (1 to 8). It writes frames while next < base + W and runs one timer for the base frame. '
     'Each ACK names one sequence number; the sender treats it as cumulative, so an ACK of frame k acknowledges all frames '
     'from base to k and moves base to k + 1. On a timeout or a CRC NACK, next is set back to base and the window is '
     'resent. Six failed attempts on the same base end the transfer with an explicit error.')
para('The receiver accepts only the expected sequence number (in-order delivery, no reordering buffer). For a frame with '
     'another number it computes d = (seq - expected) mod 2^16. If d >= 2^15 the frame is older than expected: it is '
     'counted as a duplicate and re-acknowledged, but not stored again. If 0 < d < W, an earlier frame was lost; this is '
     'normal in Go-Back-N, so the frame is dropped silently, with no NACK and no LED code. If d >= W, a correct sender '
     'could not have sent it, so the receiver replies NACK 6 and shows the LED code. With W = 1 the original '
     'Stop-and-Wait rules apply unchanged. Fig. 2 and Fig. 3 show the two schemes.')
fig('fig2_saw.png', 'Stop-and-Wait sequence with one lost DATA frame. The sender waits for the fixed 0.3 s timeout before '
    'it resends.')
fig('fig3_gbn.png', 'Go-Back-N sequence (W = 4) with one lost frame. Frames after the gap are dropped silently, and the '
    'sender goes back to the base frame after its timer expires.')
para('Because up to eight 76-byte frames (608 B) can arrive back to back, the receive ring was enlarged from 256 to '
     '1024 bytes (1023 usable), which raised bss from 16836 B to 17604 B.')
h2('B. Adaptive Retransmission Timeout')
para('The adaptive timeout follows Jacobson [2] and RFC 6298 [4]. For an RTT sample R, measured from the last write of a '
     'frame to its ACK, the first sample sets')
eq('SRTT = R,   RTTVAR = R / 2')
para('and every later sample updates, with alpha = 1/8 and beta = 1/4,', indent=False)
eq('RTTVAR = (1 - beta) RTTVAR + beta |SRTT - R|')
eq('SRTT = (1 - alpha) SRTT + alpha R')
eq('RTO = min(2.0, max(0.1, SRTT + 4 RTTVAR))')
para('After a timeout the RTO is doubled, up to 2.0 s, as in (6):', indent=False)
eq('RTO = min(2.0, 2 RTO)')
para('The initial RTO is 0.3 s, equal to the fixed baseline. Karn\'s rule [3] is applied: a sample is taken only from a '
     'frame written exactly once, so an ACK of a retransmitted frame never updates the estimate. Fig. 4 shows the '
     'procedure. In Go-Back-N the measured RTT includes the time a frame waits behind earlier frames of the same burst, '
     'so it grows with W (Section VII-D).')
fig('fig4_rto.png', 'Adaptive RTO procedure (Jacobson/Karels estimator with Karn\'s rule, 0.1 s floor, 2.0 s ceiling, '
    'doubling on timeout).')
h2('C. Table-Driven CRC-32')
para('Both firmware variants compute CRC-32/IEEE in reflected form, which is the same result as zlib and the Ethernet '
     'frame check sequence [15]: reflected polynomial 0xEDB88320 (the bit-reversed 0x04C11DB7), initial value 0xFFFFFFFF '
     'and a final XOR with 0xFFFFFFFF. The bitwise version XORs each byte into the low 8 bits and then performs eight '
     'conditional shift steps. The table version [5] uses a constant table T in flash, where T[i] is the result of the '
     'eight steps for byte value i (i = 0 ... 255). Each byte then costs one lookup:')
eq('crc = T[(crc XOR b) AND 0xFF] XOR (crc >> 8)')
para('Both builds run a boot self-test on the check string "123456789", which must give 0xCBF43926, before the board '
     'reports ready. Fig. 5 compares the two procedures. The improvement in CPU time is given by (8):')
eq('Improvement = 100 (C_bit - C_tab) / C_bit  [%]')
para('where C_bit and C_tab are the measured cycle counts per 64-byte payload.', indent=False)
fig('fig5_crc.png', 'Bitwise and table-driven CRC-32 procedures (reflected polynomial 0xEDB88320).')

# ---------------- VI Setup ----------------
h1('Implementation and Experimental Setup')
para('All hardware experiments used one NUCLEO-G0B1RE board connected to a Windows PC through the ST-LINK USB port '
     '(COM10). Table II compares the two main protocol configurations.')
table('Baseline and Optimized Protocol Configuration', [
    ['Parameter', 'Baseline', 'Optimized'],
    ['ARQ', 'Stop-and-Wait', 'Go-Back-N'],
    ['Window W', '1', '8 (max.)'],
    ['ACK handling', 'per frame', 'cumulative at sender'],
    ['Timeout', 'fixed 0.3 s', 'adaptive, init 0.3 s'],
    ['RTO limits', '-', '0.1 s to 2.0 s, x2 on timeout'],
    ['RTT samples', '-', 'Karn\'s rule'],
    ['Max. attempts', '6', '6 on same base'],
    ['CRC (build)', 'table (default)*', 'table (default)'],
    ['RX ring', '1024 B', '1024 B'],
], widths=[0.95, 1.05, 1.3])
para('*In the 270-run benchmark both modes ran on the same default table-CRC firmware, so the ARQ comparison is not '
     'affected by the CRC choice. The CRC variants were compared separately on the chip (Section VI-C).', size=8,
     indent=False, after=4)
h2('A. Benchmark Matrix and Fault Injection')
para('The benchmark script ran four modes: baseline Stop-and-Wait (saw), optimized Go-Back-N with W = 8 and adaptive RTO '
     '(gbn8a), and two extra window sizes with the fixed timeout (gbn2, gbn4). The two main modes were run under seven '
     'conditions and the extra modes under two (clean and all five faults), each with three file sizes (1000, 4000 and '
     '16384 B) and five repetitions: (2 x 7 + 2 x 2) x 3 x 5 = 270 runs. Fig. 7 shows the workflow.')
para('Faults were injected on the PC side by a subclass of the sender that overrides its write and ACK-accept hooks '
     '(Fig. 6). Each fault applies only to the first attempt of a fixed chunk: corruption of one byte after the CRC was '
     'computed (chunk 3), loss of the frame (chunk 7), a duplicate write (chunk 10), loss of the first ACK (chunk 12) and '
     'a port interruption with the port closed for 1.5 s (chunk 15). The all-five condition applies all of them in one '
     'transfer. Retransmissions are always clean.')
fig('fig6_faults.png', 'Fault injection and recovery. Faults are injected by PC-side hooks on the first attempt of '
    'chosen chunks; the board detects them through CRC and sequence checks.')
fig('fig7_bench.png', 'Benchmark workflow for one run. 270 runs were executed in about 12 minutes.')
h2('B. Metrics')
para('Transfer time T covers only the DATA phase, from the first DATA write to the ACK of the last chunk; RESET, '
     'FILE_START, statistics and readback are excluded. Throughput is')
eq('Throughput = file size (B) / T (s)')
para('After each run the PC read the board counters (CRC errors, duplicates, sequence errors, ring drops, UART '
     'overruns), read the stored file back and compared its SHA-256 with the source. The sender also logged '
     'retransmissions, timeouts and CRC NACKs. Every cell in Tables III to V is the mean of five runs.')
para('The theoretical limit in the DATA direction assumes back-to-back full frames with 10 bits per byte on the line '
     '(start, 8 data, stop) and 12 bytes of overhead per 64 payload bytes:')
eq('R_max = (115200/10) x 64/76 = 9701 B/s')
h2('C. On-Chip CRC Measurement')
para('For the CRC experiment the PC sent BENCH_REQ, and the firmware ran its CRC function 100 times over a 64-byte '
     'buffer whose first byte was the run number. Time was read from SysTick, which is clocked at the 16 MHz CPU clock, '
     'giving a resolution of one cycle (62.5 ns). The 100 CRC values were added as 32-bit numbers and compared with the '
     'same sum computed by zlib on the PC. Each build was queried five times. Interrupts stayed enabled, so the 1 ms '
     'SysTick interrupt is included in the measured time.')

# ---------------- VII Results ----------------
h1('Results')
h2('A. Transfer Time and Throughput')
rows = [['Condition'] + ['%d B' % s for s in SIZES for _ in (0,)]]
rows = [['Condition', 'Mode', '1000 B', '4000 B', '16384 B']]
for c in CONDS:
    for m, mn in (('saw', 'SaW'), ('gbn8a', 'GBN')):
        r = [CN[c] if m == 'saw' else '', mn]
        for s in SIZES:
            mu, sd = stat(m, s, c, 'time_s'); r.append('%.3f \u00b1 %.3f' % (mu, sd))
        rows.append(r)
table('Transfer Time of the DATA Phase in Seconds (Mean \u00b1 SD, n = 5 per Cell)', rows,
      widths=[0.62, 0.38, 0.75, 0.75, 0.75], size=6.5)
rows = [['Condition', 'Mode', '1000 B', '4000 B', '16384 B']]
for c in CONDS:
    for m, mn in (('saw', 'SaW'), ('gbn8a', 'GBN')):
        r = [CN[c] if m == 'saw' else '', mn]
        for s in SIZES:
            mu, sd = stat(m, s, c, 'throughput_Bps'); r.append('%.0f \u00b1 %.0f' % (mu, sd))
        rows.append(r)
table('Throughput in B/s (Mean \u00b1 SD, n = 5 per Cell; Limit 9701 B/s)', rows,
      widths=[0.62, 0.38, 0.75, 0.75, 0.75], size=6.5)
s_c = stat('saw', 16384, 'clean', 'throughput_Bps')[0]; g_c = stat('gbn8a', 16384, 'clean', 'throughput_Bps')[0]
para('Tables III and IV and Fig. 8 give the results. All 270 runs passed, with a SHA-256 match for every file and zero '
     'ring drops and UART overruns. On a clean link the optimized mode reached %.0f B/s at 16384 B, %.1f%% of the 9701 B/s '
     'limit, against %.0f B/s (%.1f%%) for Stop-and-Wait, a %.0f%% increase. The gain was similar for 1000 B (9525 against '
     '7105 B/s) because the Stop-and-Wait penalty is per frame, not per file. Standard deviations were small (at most '
     '0.026 s), so five repetitions were enough to separate the modes.' % (g_c, g_c / 9701 * 100, s_c, s_c / 9701 * 100,
                                                                          (g_c / s_c - 1) * 100))
fig('fig8_throughput.png', 'Throughput per condition for the baseline (Stop-and-Wait, fixed RTO) and the optimized mode '
    '(Go-Back-N W = 8, adaptive RTO). Bars are means of five runs, error bars one standard deviation; the dashed line is '
    'the 9701 B/s limit. Computed from 5_benchmark.csv.')
para('Under faults the picture depends on the fault type. Loss and ACK loss cost Stop-and-Wait one full 0.3 s timeout '
     '(0.30 to 0.32 s added at every size). Go-Back-N with the adaptive RTO recovered from a lost frame in about 0.15 s, '
     'and a lost ACK cost it nothing because the next ACK covered the frame. A corrupted frame was cheaper for '
     'Stop-and-Wait (one resend after NACK 1) than for Go-Back-N, which resent the eight frames of the window; at 1000 B '
     'this made Go-Back-N slower (0.158 s against 0.150 s). The interruption dominated every run that contained it: the '
     '1.5 s pause alone exceeds the whole clean transfer time of the 16384-byte file in the optimized mode.')
h2('B. Fault Recovery')
rows = [['Mode', 'Condition', 'Retx', 'Tmo', 'NACK1', 'S-CRC', 'S-Dup', 'S-Seq', 'Match']]
for m, mn in (('saw', 'SaW'), ('gbn8a', 'GBN8a'), ('gbn2', 'GBN2'), ('gbn4', 'GBN4')):
    for c in CONDS:
        x = d[(d['mode'] == m) & (d['condition'] == c)]
        if len(x) == 0: continue
        def f(col):
            v = x[col].mean(); return ('%.0f' % v) if abs(v - round(v)) < 1e-9 else ('%.1f' % v)
        rows.append([mn, CN[c], f('retransmissions'), f('timeouts'), f('nack_crc'), f('stm_crc_errors'),
                     f('stm_duplicates'), f('stm_seq_errors'), '%d/%d' % ((x.sha256 == 'MATCH').sum(), len(x))])
table('Fault Recovery Counters (Mean per Run over All Sizes; Retx = Retransmissions, Tmo = Timeouts, S- = STM32 '
      'Counters)', rows, widths=[0.42, 0.62, 0.3, 0.3, 0.38, 0.36, 0.36, 0.36, 0.4], size=6.5)
para('Table V lists the recovery counters. They were identical in all runs of each mode and condition, because each '
     'fault is applied at a fixed chunk and only once. Each injected fault was detected by the expected mechanism: the '
     'corrupted frame produced one STM32 CRC error and one NACK 1; the duplicate produced one STM32 duplicate and no '
     'retransmission; loss and ACK loss produced one timeout in Stop-and-Wait. In Go-Back-N W = 8, each loss or '
     'corruption caused eight retransmissions (the window) and seven silent sequence drops (the frames behind the gap).')
h2('C. On-Chip CRC Performance')
bit = [524178, 524187, 524186, 524183, 524185]; tab = [99425, 99455, 99423, 99423, 99424]
cb = sum(bit) / 5 / 100; ct = sum(tab) / 5 / 100; imp = (cb - ct) / cb * 100
table('On-Chip CRC-32 Measurement (100 Runs x 64 B, 5 Queries per Build, 16 MHz)', [
    ['Quantity', 'Bitwise', 'Table'],
    ['Cycles per 100 runs (range)', '524178-524187', '99423-99455'],
    ['Cycles per 64 B (mean)', '%.0f' % cb, '%.0f' % ct],
    ['Time per 64 B', '%.1f us' % (cb / 16), '%.1f us' % (ct / 16)],
    ['Cycles per byte', '%.1f' % (cb / 64), '%.1f' % (ct / 64)],
    ['Boot self-test 0xCBF43926', 'pass', 'pass'],
    ['Sum check vs. zlib', '0x2080E3CE (equal)', '0x2080E3CE (equal)'],
    ['Flash text', '2972 B', '4012 B'],
    ['bss', '17604 B', '17604 B'],
], widths=[1.35, 0.95, 0.95])
para('Table VI gives the CRC results. The table version needed %.0f cycles per 64-byte payload against %.0f for the '
     'bitwise version, a speed-up of %.2fx; by (8) the improvement is %.1f%%. Both builds passed the boot self-test and '
     'produced the same sum as zlib (0x2080E3CE), so the faster version gives identical results. The cost is 1040 B of '
     'flash (1024 B table plus code). The original firmware, before this work, used 2720 B of text and 16836 B of bss. '
     'At 115200 baud a 76-byte frame takes about 6.6 ms on the line, so even the bitwise CRC (0.33 ms) was not the '
     'throughput bottleneck; the gain is CPU time freed in the receiver loop.' % (ct, cb, cb / ct, imp))
h2('D. Effect of Window Size')
rows = [['W', 'Mode', 'Clean 16384 B', 'All five 16384 B', 'Retx (all five)']]
for m, w, nm in (('saw', 1, 'SaW, fixed'), ('gbn2', 2, 'GBN, fixed'), ('gbn4', 4, 'GBN, fixed'), ('gbn8a', 8, 'GBN, adaptive')):
    a = stat(m, 16384, 'clean', 'throughput_Bps'); b = stat(m, 16384, 'all5', 'throughput_Bps')
    rt = d[(d['mode'] == m) & (d['condition'] == 'all5')]['retransmissions'].mean()
    rows.append([str(w), nm, '%.0f \u00b1 %.0f' % a, '%.0f \u00b1 %.0f' % b, '%.0f' % rt])
table('Window Size Effect: Throughput in B/s (Mean \u00b1 SD, n = 5)', rows, widths=[0.25, 0.75, 0.8, 0.85, 0.55],
      size=6.5)
fig('fig9_window.png', 'Throughput against window size for the clean link and for all five faults. W = 1 is the '
    'Stop-and-Wait baseline; W = 2 and 4 use the fixed 0.3 s RTO; W = 8 uses the adaptive RTO.')
para('Table VII and Fig. 9 show that any window of two or more reached the same clean throughput (9699 to 9700 B/s at '
     '16384 B). With all five faults, W = 8 with the adaptive RTO was fastest (4935 B/s), and W = 2 and W = 4 with the '
     'fixed timeout were close to each other (4600 and 4554 B/s). Larger windows resent more frames after an error '
     '(6, 12 and 16 retransmissions). The W = 8 result combines two changes (window and RTO), so the table does not '
     'isolate the effect of the window alone under faults.')
para('Measured RTT samples (Karn-filtered, write to ACK) had mean values of 3.30 ms for Stop-and-Wait and 6.62, 19.44 and '
     '44.44 ms for W = 2, 4 and 8 on the clean link; the largest clean sample was 47 ms (W = 8). The 0.1 s RTO floor is '
     'therefore about twice the largest clean RTT.')
h2('E. Functional and Regression Tests')
table('Regression and Functional Tests', [
    ['Test set', 'Scope', 'Result'],
    ['Offline (fake port)', 'framing, resync, 5 faults, NACK 6/7/8, GBN W=2/4/8, adaptive RTO', '31/31 pass'],
    ['  of which earlier', 'Stop-and-Wait suite', '21/21'],
    ['  of which new', 'GBN, window rules, RTO', '10/10'],
    ['Hardware', 'self-test, 4000 B transfer, 5 faults, NACK 6/7/8', '13/13 pass'],
    ['LED probe', '7 status/NACK blink patterns', '7/7 correct'],
    ['Benchmark', '270 runs, SHA-256 readback', '270/270 match'],
], widths=[0.9, 1.7, 0.7])
para('Table VIII summarises the tests. The offline suite runs the sender against a simulated board; the hardware suite '
     'and the LED probe ran on the real board. The offline suite checks that a Go-Back-N gap inside the window is dropped '
     'without a NACK and that a frame beyond the window gives NACK 6; the LED probe confirmed that NACK 6 is shown as two '
     'short blinks.')

# ---------------- VIII Discussion ----------------
h1('Discussion and Limitations')
para('*Window size on a clean link.* The measured W = 2 RTT (about 6.6 ms) is close to the 6.6 ms a 76-byte frame needs '
     'on the line, so two frames in flight already keep the link busy. Larger windows only add queueing, which is why '
     'the clean throughput did not change with W and why the measured RTT grew with W.')
para('*Timeouts dominate faulty runs.* Without the interruption, the time lost to a fault is set mainly by how long the '
     'sender waits before resending. The adaptive RTO settles around 0.1 to 0.2 s in Go-Back-N because its RTT samples '
     'include queueing behind earlier frames. A '
     'smaller window or an RTT measured per frame on the line would allow a lower floor, but the 0.1 s floor is only '
     'about twice the largest clean RTT (47 ms), so lowering it further would risk spurious timeouts.')
para('*The interruption dominates.* A 1.5 s port closure is longer than the full clean transfer of 16 KB in the '
     'optimized mode. Neither ARQ scheme can hide it; only faster detection of the reopened port would help.')
para('*Validity limits.* All faults were injected in software on the PC side. No real line noise, framing errors or '
     'electrical faults were tested, and the board was connected through the ST-LINK USB bridge rather than a long '
     'physical UART line. Only one board and one PC were used. The file size is limited to 16 KB by the RAM buffer. The STM32G0 hardware CRC unit [10] was not used. The '
     'CRC timing includes the SysTick interrupt, so the cycle counts are slightly above the pure CRC cost. The '
     'optimized mode combines Go-Back-N and the adaptive RTO, so their individual effects under faults are not fully '
     'separated by the present matrix.')

# ---------------- IX Conclusion ----------------
h1('Conclusion')
para('A fault-tolerant UART file-transfer system between a PC and an STM32G0B1RE was built and measured. In 270 hardware '
     'runs over seven link conditions every file was received intact, as checked by SHA-256. Go-Back-N with an adaptive '
     'timeout raised the clean-link throughput from 7126 to 9699 B/s for a 16384-byte file, which is the framing limit '
     'of the link, and shortened recovery from lost frames and lost ACKs. The table-driven CRC-32 reduced the on-chip '
     'CRC time per 64-byte payload by 81.0% for 1040 B of flash. Stop-and-Wait remains the default ARQ mode and is still '
     'slightly cheaper than Go-Back-N when an isolated frame is corrupted.')

# ---------------- X Future work ----------------
h1('Future Work')
para('The following items were not implemented. A dynamic window that shrinks after errors could combine the clean '
     'throughput of Go-Back-N with the low resend cost of Stop-and-Wait. Larger files could be stored in on-chip flash '
     'instead of RAM. The interruption case needs faster port-reopen detection. Selective Repeat [1] or forward error '
     'correction would avoid resending a whole window. Other targets and baud rates, reduction of the RAM footprint, '
     'message authentication or encryption of the payload, and tests with real line noise on a physical UART cable are '
     'also open.')

h1('Acknowledgment', numbered=False)
para('The authors thank Prof. Shailesh Kulkarni, Department of Electronics and Telecommunication Engineering, '
     'Vishwakarma Institute of Technology, Pune, for his guidance during this project in course ET3289.')

h1('References', numbered=False)
refs = open('C:/Users/Asus/Desktop/ESD/report/paper_refs.md', encoding='utf-8').read().splitlines()
import re
for line in refs:
    mm = re.match(r'^\[(\d+)\] (.*)$', line)
    if mm:
        p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.left_indent = Inches(0.25); p.paragraph_format.first_line_indent = Inches(-0.25)
        p.paragraph_format.space_after = Pt(1)
        r = p.add_run('[%s]\t' % mm.group(1)); r.font.size = Pt(8)
        rich(p, mm.group(2), 8)
        p.paragraph_format.tab_stops.add_tab_stop(Inches(0.25))
doc.save(OUTP)
print('saved', fign[0], 'figs', tabn[0], 'tables', eqn[0], 'eqs')
