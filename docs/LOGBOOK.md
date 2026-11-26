# GhostLink Lite - Project Logbook (ET3289 guideline e)

Project: reliable PC-to-STM32 file transfer over UART with CRC32, ACK/NACK, Stop-and-Wait ARQ,
fault injection, SHA-256 verification and a PWM status LED.
Hardware: NUCLEO-G0B1RE (STM32G0B1RE, Arm Cortex-M0+). Toolchain: GNU Arm GCC 12.2, OpenOCD 0.12.

> Rows marked *(fill in)* are earlier work that happened before this record was kept; add your own dates.

| # | Date | Phase | Work done | Evidence / result |
|---|---|---|---|---|
| 1 | *(fill in)* | Problem definition | Chose a communication-based system: reliable transfer over an unreliable UART link. Defined goals: detect errors, recover from loss/duplication, prove integrity. | Study guide sections 1–2 |
| 2 | *(fill in)* | Protocol design | Frame format A5 5A, VER, TYPE, SEQ, LEN, PAYLOAD (≤64), CRC32. Message types, NACK codes, Stop-and-Wait rules. | `docs/PROTOCOL.md` |
| 3 | *(fill in)* | Stages 1–5 (first version) | Banner/echo, packets + CRC, sequence logic, five faults, file transfer. | Stage results in study guide section 11 |
| 4 | 17-11-2026 | Tool setup | Installed Arm GNU Toolchain 12.2, OpenOCD 0.12 (xPack), CMake 4.4.4, STM32CubeIDE 2.3.0, STM32CubeMX 6.19.0. Python 3.12 + pyserial 3.5 already present. | Each tool reports its version |
| 5 | 17-11-2026 | Firmware (bare metal) | Register-level USART2 driver (RX interrupt + 256-byte ring buffer), SysTick 1 ms tick, receive state machine, bit-wise CRC32 with boot self-test, sequence/duplicate logic, 16 KB file buffer, readback, 13 statistics counters. | `firmware/*.c`; flashed via ST-LINK, "Verified OK" |
| 6 | 17-11-2026 | Firmware smoke test | RESET, DATA, duplicate, corrupted frame, out-of-order frame sent by hand. | ACK / re-ACK / NACK 1 / NACK 6 as expected; data CRC matched PC |
| 7 | 17-11-2026 | PC software | `gl_protocol`, `gl_sender`, `gl_faults`, `gl_file`, Tkinter app, `hw_test.py`, `test_offline.py`. | Offline suite 21/21 |
| 8 | 17-11-2026 | Hardware validation | `hw_test.py COM10`: clean 4000-byte transfer, five faults, NACK 6/7/8. | 13/13 PASS, SHA-256 MATCH |
| 9 | 17-11-2026 | GUI demo | Run demo D0–D6 on the board. | 7/7 PASS; D6 (all five faults) data CRC 0xCBF15657 on both sides |
| 10 | 17-11-2026 | PWM status LED | TIM2 CH1 PWM on PA5 (LD4): breathing idle, ACK flash, 3-flash error, 1 s "file done". | Rebuilt (2492 B flash), reflashed, `hw_test.py` 13/13 PASS |
| 11 | 18-11-2026 | Simpler LED states | Replaced the first LED patterns with 4 clear states: slow blink = idle, steady ON = receiving, fast flicker 1 s = error, 3 long blinks = file done. | Rebuilt (2496 B flash), reflashed, `hw_test.py` 13/13 PASS |
| 12 | 18-11-2026 | Counted LED blink codes | Idle blink looked the same as the "done" blinks, so replaced again: dim glow = idle, 1 long flash = file done, 1-5 short blinks = error type. Verified by reading TIM2_CCR1 from the chip (`led_probe.py`). | 2560 B flash; all 7 patterns correct; `hw_test.py` 13/13 |
| 13 | 18-11-2026 | LED test buttons + paced demo | Added five app buttons that trigger blink codes 1-5; Run demo now waits for each LED code so the LED stays in step with the log. | All five buttons measured correct on the chip; demo 7/7 |
| 14 | 18-11-2026 | USER button + easier app | Blue USER button (PC13) replays the last LED code. App auto-connects, greys out buttons while busy, shows an LED hint line; `Start GhostLink.bat` launcher added. | 2720 B flash; LED patterns correct; `hw_test.py` 13/13 |
| 15 | 17-11-2026 | Documentation | Logbook, user + troubleshooting manual, optimization and product analysis. | `docs/` |
| 16 | 19-11-2026 | More test data + clearer app | Tested 1 B to 16384 B and special data patterns (zeros, 0xFF, text, only A5 5A markers), with and without faults. App got numbered steps, a test-data size picker, a small-file fault warning, a FAILED banner and a coloured log. | All transfers matched; 21/21, 13/13, 7/7 |
| 17 | 19-11-2026 | ARQ + CRC improvements | Optional Go-Back-N (W 2..8, set by RESET payload; in-window gaps dropped silently without NACK/LED), adaptive RTO (Jacobson/Karels, 0.1..2.0 s, Karn), table CRC32 (const 1 KB in flash), UART ring 256 -> 1024 B, BENCH_REQ for CRC timing, `benchmark.py`, ARQ mode control in the app. Stop-and-Wait + fixed 0.3 s stay the default. | Flash 2720 -> 4012 B (bitwise build 2972 B), RAM bss 16836 -> 17604 B. CRC per 64 B: 5242 -> 994 cycles. 270 benchmark runs all SHA-256 MATCH; 16384 B clean 7126 -> 9699 B/s (limit 9701). 31/31, 13/13, LED all correct. `logs/5_benchmark.*`, `logs/6_crc_bench.log` |

## Problems met and how they were solved
| Problem | Cause | Fix |
|---|---|---|
| Old firmware answered FILE_START with NACK 4 | Message type not implemented | Added FILE_START handling |
| UART is a byte stream, packets arrive split or joined | No packet boundaries in UART | Start marker + length + CRC framing; PC StreamParser resyncs |
| Lost packet invisible to the STM32 | Nothing arrives, so nothing to count | Detected only by PC timeout; PC and STM32 counters kept separate |
| Retransmission after lost ACK would be stored twice | Sender cannot tell data loss from ACK loss | Sequence numbers; STM32 re-ACKs `seq == last` without storing |
| CRC bench check value was always 0 | CRC is linear: XOR of the 100 test CRCs cancels to 0 | Results are added (32-bit sum) instead; board sum equals PC zlib sum |
| Oversized file could overflow RAM | Buffer is fixed 16 KB | FILE_START refused with NACK 7; chunk past announced size also NACK 7 |
