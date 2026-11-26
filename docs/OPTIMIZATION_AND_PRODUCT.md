# GhostLink Lite - Optimization (guideline d) and Prototype-to-Product Analysis (guideline g)

## Part 1: Space and time optimization

### Measured build size (arm-none-eabi-size, -Os)
| Section | Bytes | Of available |
|---|---|---|
| text (code + constants in flash) | 4,012 (table CRC, default); 2,972 with -CrcBitwise; 2,720 before the optimizations | 0.8 % of 512 KB flash |
| data | 4 | - |
| bss (RAM) | 17,604 (16,836 before) | 11.9 % of 144 KB SRAM |

RAM breakdown: 16,384 B file buffer (by design) + 1,024 B UART ring buffer (was 256 B; enlarged so a Go-Back-N window of 8 frames fits) + ~196 B protocol state and counters.
Without the file buffer the firmware needs about 1.2 KB of RAM.

### Space decisions
| Decision | Saving / reason |
|---|---|
| Bare-metal registers instead of the HAL library | Whole firmware is about 4 KB of flash; a HAL UART + TIM build pulls in several KB of driver code |
| Table CRC32 (default) vs bit-by-bit | Table costs 1,040 B flash but is 5.27x faster on the chip (62.1 us vs 327.6 us per 64 B); bitwise kept as a build option (-CrcBitwise) |
| `-Os`, `-ffunction-sections -fdata-sections`, `--gc-sections` | Unused functions removed at link time |
| Fixed 16 KB buffer, no `malloc` | No heap, no fragmentation, worst-case RAM known at build time |
| Receiver keeps only the expected seq | In-order Go-Back-N receiver, no per-frame buffer needed |
| Readback reuses the stored buffer | No second copy of the file |

### Time decisions
| Decision | Effect |
|---|---|
| RX interrupt -> 1,024-byte ring buffer, processing in main loop | No byte lost while a frame is processed: `ring_drops = 0`, `uart_overruns = 0` in all tests |
| Partial-frame timeout 200 ms (SysTick) | Receiver never hangs on a broken frame |
| Bad header (VER/LEN) rejected after 6 bytes | Does not wait for a payload that will never be valid |
| PWM in hardware (TIM2) | LED brightness costs no CPU time; the main loop only updates a compare value |

### Measured performance
| Test | Result |
|---|---|
| Clean 4,000-byte transfer (63 chunks) | 0.56–0.58 s ≈ 6.9–7.1 KB/s |
| Theoretical UART ceiling at 115,200 baud 8N1 | 11,520 B/s |
| 2,000 bytes with all five faults (incl. a deliberate 1.5 s port close) | 2.76 s, SHA-256 MATCH |

The gap to the ceiling is the Stop-and-Wait idle time (waiting for each ACK) plus 12 bytes of header/CRC per 64-byte payload (84 % payload efficiency).
Trade-off chosen: simplicity and provable correctness over speed (a sliding window would be faster but more complex; excluded by the brief).

## Part 2: Converting the prototype into a product

### Target use cases
Reliable configuration/firmware-data download to field devices, data logger offload, or any link where a corrupted or duplicated byte is unacceptable (industrial controllers, instruments, automotive service tools).

### What changes from prototype to product
| Area | Prototype | Product |
|---|---|---|
| Hardware | NUCLEO dev board with on-board ST-LINK | Custom PCB with STM32G0 (smaller/cheaper variant sized to the real buffer need), USB-UART bridge or native USB, ESD protection on the connector, status LED |
| Storage | 16 KB RAM, lost on power-off | Write verified file to internal flash or external SPI flash; keep RAM as staging buffer |
| Integrity | CRC32 per packet + running data CRC; SHA-256 on PC only | Add end-to-end hash or signature checked on the device before committing to flash |
| Security | None (CRC is not security) | Authenticated messages (e.g. HMAC or signed images) so only trusted senders are accepted |
| Throughput | Stop-and-Wait ≈ 7 KB/s | Sliding window or larger frames and higher baud if volume grows |
| Robustness | Port-close interruption tested; USB unplug not tested | Resume-after-power-loss (store progress in flash), brown-out detection, watchdog timer |
| Software | Bare-metal super-loop | Same is fine for this load; add an RTOS only if more tasks (sensors, display, networking) are added |
| PC app | Python + Tkinter | Packaged installer (e.g. PyInstaller), logging to file, firmware-version check on connect |
| Testing | Hardware test script 13/13, demo 7/7 | Automated test rig, long soak tests, EMC tests |
| Compliance | – | EMC/ESD testing and the certifications required for the target market |
| Documentation | Logbook, manual, protocol spec | Versioned protocol spec, service manual, release notes |

### Bill-of-materials direction (no prices quoted)
MCU (STM32G0 family), USB-UART bridge or USB-capable MCU, 3.3 V regulator, crystal (optional, HSI is enough at 115,200 baud), LED + resistor, connector, ESD diodes, optional SPI flash, PCB and enclosure.
Prices depend on volume and supplier and should be taken from distributor quotes at the time of design.

### Known limitations of the current prototype
- Real USB unplug not tested: it also cuts power to the board.
- File lives in RAM (16 KB) and is lost on reset.
- SHA-256 is computed on the PC only.
- ACK loss is simulated by ignoring a real ACK.
- 16-bit sequence number wraps at 65,535 (never reached with a 16 KB file of 64-byte chunks).
