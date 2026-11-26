# GhostLink Lite - User and Troubleshooting Manual (ET3289 guideline f)

## 1. What you need
- NUCLEO-G0B1RE board and its USB cable (the only cable needed).
- Windows PC with: Python 3.12 + pyserial, Arm GNU Toolchain, OpenOCD (all installed on the project PC).
- Optional external LED: header pin D13 → 330 Ω resistor → LED long leg; LED short leg → GND.

## 2. Folder layout
| Path | Contents |
|---|---|
| `firmware/` | STM32 C code, linker script, `build.ps1` |
| `pc/` | `ghostlink_app.py` (GUI), protocol/sender/fault/file modules, `hw_test.py`, `test_offline.py` |
| `docs/` | Protocol, logbook, this manual, product analysis |

## 3. Flash the firmware
From the `ESD` folder:
```
powershell -ExecutionPolicy Bypass -File firmware\build.ps1 -Flash
```
Success shows a size line and `** Verified OK **`. The green LED glows dimly (steady).

## 4. Use the app
1. Double-click **Start GhostLink.bat** in the `ESD` folder (or run `python pc\ghostlink_app.py`). If the board is plugged in, the app connects by itself.
2. **COM port**: pick the one named *STMicroelectronics STLink Virtual COM Port* (COM10 on the project PC). Click **Connect**; the status turns green when the board answers.
3. **File**: *Browse file…* (max 16,384 bytes) or *Use test data* (pick a size: 100, 1000, 2000, 5000 or 16384 bytes).
4. **Faults**: tick any of the five faults (they hit chunks 3, 7, 10, 12, 15 on the first attempt only; the log warns if the file is too small for a fault to happen).
5. **Send file**: transfers, reads the file back from the board, compares SHA-256 → **MATCH** or **MISMATCH**.
6. **Run demo**: 7 automatic cases D0–D6, with a short pause after each so the LED finishes its code (about 30 s in total); the log ends with `Demo result: 7/7 cases passed`.
7. **Export log** saves the timestamped log for your records. **Stop** cancels a running transfer.

Counters: *PC side* = what the PC injected or observed. *STM32 side* = what the board measured (shown as change since before the transfer; stored chunks/bytes are absolute).

## 5. LED meaning (onboard LD4)
| LED | Meaning |
|---|---|
| Steady dim glow | Board running (waiting or receiving). The LED never blinks by itself |
| 1 long flash (1 s) | Whole file received |
| 1 short blink | CRC error: a corrupted packet was rejected (NACK 1) |
| 2 short blinks | Wrong sequence number (NACK 6) |
| 3 short blinks | File or chunk too big (NACK 7) |
| 4 short blinks | Bad read range (NACK 8) |
| 5 short blinks | Unknown message type (NACK 4) |
| Completely off | Firmware not running (see troubleshooting) |

Each code has a short dark gap before and after it. Codes are queued, so during *Run demo* the LED can run a few seconds behind the app.
Lost packets, duplicates, lost ACKs and interruptions cause no blink: the board cannot see them (the PC recovers by timeout).
To see each error code from the app: connect, then click a button in the row **LED error codes** (1 blink: CRC error ... 5 blinks: unknown message). Each sends one message the board must reject.
To check the LED electrically: `python pc\led_probe.py COM10` (disconnect the app first) reads the LED's PWM register from the chip and prints the measured pattern.

## 5a. Buttons on the board
| Button | What it does |
|---|---|
| Blue **USER** (B1) | Replays the last LED code (the last long flash or the last 1-5 blink error code), so you can count the blinks again. Does nothing if no code has happened since power-up or reset |
| Black **RESET** (B2) | Restarts the firmware. Clears the stored file, the counters and the remembered LED code. Use it for a clean start |

While a transfer or test is running, the app's buttons are greyed out. The green line in the *LED error codes* box says what to watch for on the LED.

## 6. Command-line tests
```
python pc\test_offline.py          (no board needed, expects all PASS)
python pc\hw_test.py COM10         (board needed, expects TOTAL: 13/13)
```
Close or disconnect the GUI first, only one program can hold the COM port.

## 7. Troubleshooting
| Symptom | Likely cause | Fix |
|---|---|---|
| No STLink COM port in the list | Cable is charge-only, driver missing, or board not powered | Use a data cable; check *Device Manager → Ports* for *STLink Virtual COM Port*; reinstall STM32CubeIDE (it installs the ST-LINK driver); click **Refresh** |
| "Access denied" / port busy | Another program (app, `hw_test.py`, a serial terminal) holds the port | Disconnect/close the other program |
| Connect stays red / no STATS reply | Firmware not flashed or crashed; wrong port | Reflash (section 3); choose the STLink port, not a Bluetooth COM port |
| LED completely off | Firmware not running | Press the black RESET button; reflash |
| `build.ps1`: compiler not found | PATH not refreshed after install | Open a new terminal; check `arm-none-eabi-gcc --version` |
| `build.ps1 -Flash`: "Error connecting DP" / no device | ST-LINK busy (CubeIDE debug session open) or USB issue | Close CubeIDE/CubeProgrammer, replug USB, retry |
| Log shows many timeouts on a clean transfer | Wrong baud or a different board/firmware | Confirm firmware flashed from this project (115200 8N1) |
| `SendFailed` with NACK 7 | File larger than 16,384 bytes | Use a smaller file (limit is the RAM buffer) |
| SHA-256 MISMATCH | Data corrupted in storage or readback | Re-run; if repeatable, check `ring_drops`/`uart_overruns` counters and report |
| After unplugging USB the file is gone | File lives in RAM, board lost power | Expected (see limitations); send again |
