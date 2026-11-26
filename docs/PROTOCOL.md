# GhostLink Lite wire protocol (single source of truth for firmware + PC)

UART 115200 8N1, no flow control. Board: NUCLEO-G0B1RE, USART2 via ST-LINK VCP (COM10 on this PC).
All multi-byte fields little-endian.

## Frame
| off | size | field |
|---|---|---|
| 0 | 2 | start A5 5A |
| 2 | 1 | VER = 1 |
| 3 | 1 | TYPE |
| 4 | 2 | SEQ (u16) |
| 6 | 2 | LEN (u16, 0..64) |
| 8 | LEN | PAYLOAD |
| 8+LEN | 4 | CRC32 over bytes VER..PAYLOAD (not the start marker) |

CRC-32/IEEE (zlib): poly 0xEDB88320 reflected, init 0xFFFFFFFF, final xor 0xFFFFFFFF. crc("123456789") = 0xCBF43926.

## Types
| TYPE | name | dir | payload |
|---|---|---|---|
| 0x01 | DATA | PC->MCU | 1..64 data bytes |
| 0x02 | ACK | MCU->PC | empty; SEQ = acked seq |
| 0x03 | NACK | MCU->PC | 1 byte reason; SEQ = received seq (untrusted for reason 1) |
| 0x10 | STATS_REQ | PC->MCU | empty |
| 0x11 | STATS_RSP | MCU->PC | 13 x u32 (52 bytes), order below |
| 0x20 | RESET | PC->MCU | empty = Stop-and-Wait, or 1 byte W (0/1 = Stop-and-Wait, 2..8 = Go-Back-N window) -> ACK; W > 8 or LEN > 1 -> NACK 8 |
| 0x30 | FILE_START | PC->MCU | u32 file size -> ACK, or NACK 7 (size > 16384), NACK 8 (size 0 / bad len) |
| 0x40 | READ_REQ | PC->MCU | u16 offset, u16 count (1..60) |
| 0x41 | READ_RSP | MCU->PC | u16 offset + count data bytes; SEQ echoed |
| 0x50 | BENCH_REQ | PC->MCU | empty: board runs CRC32 of a 64-byte buffer 100 times |
| 0x51 | BENCH_RSP | MCU->PC | u32 runs, u32 CPU cycles (16 MHz, SysTick based), u32 sum of results, u8 impl (0 bitwise, 1 table) |

Control frames (STATS_REQ, RESET, FILE_START, READ_REQ) do not use or change the DATA sequence state; their SEQ is just echoed in the reply.

## NACK reasons
1 CRC mismatch, 4 unknown type, 6 unexpected seq, 7 too big, 8 bad range.

## STATS_RSP counter order (u32 each)
0 frames_ok (CRC-valid frames), 1 crc_errors, 2 invalid_packets, 3 duplicates, 4 seq_errors,
5 timeouts (partial frame abandoned after 200 ms), 6 acks_sent, 7 nacks_sent,
8 stored_chunks, 9 stored_bytes, 10 data_crc (running CRC32 of accepted DATA payloads, this session),
11 ring_drops, 12 uart_overruns.
RESET clears: expected seq=0, last seq=none, file (size 0, inactive), stored_chunks, stored_bytes, data_crc.
Error counters (0-7, 11, 12) are cumulative since boot; the PC diffs them.

## Firmware behaviour
- Byte state machine: wait A5 -> wait 5A (another A5 stays) -> collect. After 6 header bytes: VER!=1 or LEN>64 -> invalid_packets++, silently back to wait.
- Partial frame idle > 200 ms -> timeouts++, drop.
- DATA: seq==expected -> store (if a file is active and offset+len > size -> NACK 7, not stored), update data_crc, last=seq, expected++, ACK.
  Stop-and-Wait (W=1, default): seq==last -> duplicates++, ACK, not stored. Else seq_errors++, NACK 6.
  Go-Back-N (W>1, set by RESET): d = (seq - expected) mod 65536.
  d >= 0x8000 (behind, already stored) -> duplicates++, re-ACK, not stored.
  0 < d < W (inside the window, after a gap) -> seq_errors++, silently discarded: no NACK, no LED code
  (this is the normal Go-Back-N side effect of one lost frame; the sender goes back on timeout).
  d >= W (a correct sender can never do this) -> seq_errors++, NACK 6 + LED code 2.
  ACKs are cumulative in GBN: ACK n means every seq up to n is stored.
  With no file active, DATA is still accepted/ACKed and counted (data_crc, stored_chunks/bytes) but bytes are not kept.
- READ_REQ: offset+count > stored_bytes or count 0 or count > 60 -> NACK 8.
- UART RX ring buffer 1024 bytes (1023 usable). Max window 8: 8 x 76-byte frames = 608 B (+76 for a duplicated frame) always fit, even if the main loop is busy.
- CRC32 is table-driven (256 x u32 const table in flash, 1 KB). Build with `build.ps1 -CrcBitwise` for the old bit-by-bit loop. Boot self-test 0xCBF43926 in both.
- Boot banner (plain text, outside frames): "GHOSTLINK READY\r\n", or "GHOSTLINK CRC SELFTEST FAIL\r\n".

## PC sender rules
Timeout 0.3 s, max 6 attempts (1 + 5 retries). ACK with right seq = success. NACK reason 1 (any seq) = retransmit.
Other NACK = SendFailed immediately. All attempts exhausted = SendFailed.

Options (defaults = the rules above):
- `window=W` (2..8): Go-Back-N. Up to W DATA frames unACKed; one timer on the oldest (base); cumulative ACK moves base.
  Timeout or CRC NACK -> resend everything from base. 6 timeouts/CRC NACKs in a row without progress -> SendFailed.
  Other NACK -> SendFailed. W=1 uses the unchanged Stop-and-Wait code.
- `adaptive=True`: RTO by Jacobson/Karels: first sample R: SRTT=R, RTTVAR=R/2; then RTTVAR=3/4 RTTVAR+1/4|SRTT-R|,
  SRTT=7/8 SRTT+1/8 R; RTO=SRTT+4 RTTVAR, limited to 0.1..2.0 s; initial 0.3 s; RTO doubles on a timeout.
  Karn's rule: only frames sent exactly once give RTT samples. Default = fixed 0.3 s.
