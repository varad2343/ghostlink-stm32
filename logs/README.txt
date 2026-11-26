GhostLink Lite - test logs
All logs were produced on the real NUCLEO-G0B1RE board (COM10), except 1_offline_tests.log, which needs no board.

1_offline_tests.log   PC code tested with a simulated board      -> 31/31 passed
2_hardware_tests.log  13 checks on the real board                -> 13/13 passed
3_led_measurement.log LED brightness register read from the chip -> all 7 patterns correct
4_app_run_demo.log    Log from the app's "Run demo" button        -> 7/7 cases passed
5_benchmark.csv/.log  270 ARQ benchmark runs (SAW vs GBN, fixed vs adaptive RTO) -> 270/270 MATCH
6_crc_bench.log       CRC32 timing on the chip, bitwise vs table build
