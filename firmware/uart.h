/* uart.h - interface of the USART2 driver (uart.c) and the ms clock.
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24) */
#ifndef UART_H
#define UART_H
#include <stdint.h>

// Lost-data counters, read by ghostlink.c for the STATS reply. volatile because the ISR updates them.
extern volatile uint32_t uart_ring_drops;   // bytes dropped because the ring buffer was full
extern volatile uint32_t uart_overruns;     // bytes lost in hardware (ORE), main loop too slow

void uart_init(void);                             // USART2 + SysTick, call once
int  uart_read(uint8_t *b);                       /* 1 if a byte was taken from the ring */
void uart_write(const uint8_t *data, uint32_t len);   // blocking send
void uart_puts(const char *s);                    // send a string (no trailing 0)
uint32_t cycles_now(void);                        // CPU cycles (16 MHz), for short timings
uint32_t millis(void);                            // ms since start (SysTick)

#endif
