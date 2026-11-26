# GhostLink — Reliable UART File Transfer on STM32 (Bare-Metal C)

Bare-metal STM32G0B1 firmware + Python PC app that sends files over a noisy UART link and **guarantees they arrive intact**. It uses its own framed protocol with CRC-32, sequence numbers and ARQ (Stop-and-Wait and Go-Back-N up to window 8). It's fault-tested against corruption, frame loss, duplicates, lost ACKs and cable interruption.

![Demo: 7 of 7 cases passed](media/fig_demo_7of7.jpg)

## Highlights
- **No HAL, no CubeMX:** own startup code, vector table, linker script and register-level UART/LED drivers for the Cortex-M0+.
- **Protocol:** `A5 5A | VER | TYPE | SEQ | LEN | PAYLOAD(≤64) | CRC32`. Full spec in [docs/PROTOCOL.md](docs/PROTOCOL.md).
- **Go-Back-N reaches 9,525 B/s**, 98.2% of the theoretical 9,701 B/s UART limit at 115200 baud (Stop-and-Wait: 7,105 B/s).
- **Table CRC-32 is about 5.3× faster** than bitwise on the chip: 994 vs ~5,242 cycles per 64 B, measured with SysTick.
- **Fault injection:** 5 fault types, all transfers verified with SHA-256 readback (5/5 MATCH in every benchmark condition).
- LED status codes on the board, plus a Tkinter GUI with automatic demo (D0–D6).

## Hardware
- NUCLEO-G0B1RE (STM32G0B1RE, Cortex-M0+, 16 MHz HSI)
- USART2 over the ST-LINK virtual COM port, 115200 8N1
- Optional LED: D13 → 330 Ω → LED → GND

## Repository layout
| Path | Contents |
|---|---|
| `firmware/` | C sources, `stm32g0b1.ld`, `build.ps1` |
| `pc/` | GUI (`ghostlink_app.py`), protocol, sender, fault injection, tests, benchmark |
| `docs/` | Protocol, user manual, logbook, optimization notes |
| `logs/` | Real hardware test and benchmark logs |
| `paper/` | IEEE-format paper, full report, slides, figures |
| `media/` | Demo video and screenshots |

## Build and run
Needs the Arm GNU Toolchain, OpenOCD, and Python 3.12 with `pyserial`.
```powershell
powershell -ExecutionPolicy Bypass -File firmware\build.ps1 -Flash
python pc\test_offline.py          # protocol tests without the board
python pc\ghostlink_app.py         # GUI
python pc\benchmark.py COM10       # full ARQ benchmark
```
`COM10` is the port on our PC; use whichever port your ST-LINK shows.

## Results
![Throughput](paper/figures/fig8_throughput.png)

Raw numbers are in [logs/5_benchmark.log](logs/5_benchmark.log) and [logs/6_crc_bench.log](logs/6_crc_bench.log).

## Team
ET3289 Embedded System Design, ENTC, Batch F:
- **Varad Bhoir**
- Ubaid Tukdi
- Sammyag Solanki
