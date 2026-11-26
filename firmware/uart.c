/* uart.c - USART2 driver and 1 ms SysTick clock.
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)

   RX is interrupt driven into a ring buffer, TX is polled. At 115200 baud a byte arrives
   every ~87 us, so the ISR parks it in the ring and the main loop reads it later.
   head is written only by the ISR, tail only by the main loop, so no locking is needed.
   head == tail means empty, one slot stays unused to tell full from empty.
   PC -> USB -> ST-LINK -> USART2 (PA2 TX / PA3 RX, 115200 8N1). */
#include "uart.h"
#include "board.h"

// 1024 slots, 1023 usable. Was 256: Go-Back-N sends up to GL_MAX_WINDOW = 8 frames of
// 76 bytes back to back and they all have to fit. Costs 768 B more RAM.
#define RING_SIZE 1024u

static volatile uint8_t ring[RING_SIZE];
static volatile uint16_t head;          /* written by the interrupt */
static volatile uint16_t tail;          /* read by the main loop */
static volatile uint32_t ms_ticks;      // counted by SysTick

volatile uint32_t uart_ring_drops;      // bytes lost, ring full
volatile uint32_t uart_overruns;        // bytes lost in hardware (ORE)

// 1 ms tick, set up in uart_init()
void SysTick_Handler(void) { ms_ticks++; }

// ms since uart_init(). 32-bit, wraps after ~49 days.
uint32_t millis(void) { return ms_ticks; }

// CPU cycle count (16 MHz) for timing short code, e.g. the CRC benchmark.
// = ms_ticks * 16000 + cycles elapsed in the current ms (SysTick counts down).
// Re-read if a tick happened between reading ms_ticks and CVR.
// Wraps after ~268 s, only use it for short differences.
uint32_t cycles_now(void)
{
    uint32_t ms, cvr;
    do {
        ms = ms_ticks;
        cvr = SYST_CVR;
    } while (ms != ms_ticks);
    return ms * (SYSCLK_HZ / 1000u) + (SYSCLK_HZ / 1000u - 1u - cvr);
}

// USART2 ISR (name must match the vector table in startup.c): byte received or overrun.
// Keep it short, it blocks the main loop.
void USART2_LPUART2_IRQHandler(void)
{
    uint32_t isr = USART2_ISR;           // one snapshot of the flags
    if (isr & USART_ISR_ORE) {           /* hardware overrun: a byte was lost before we read it */
        USART2_ICR = USART_ICR_ORECF;    // must clear or the interrupt re-fires at once
        uart_overruns++;
    }
    if (isr & USART_ISR_RXNE) {
        uint8_t b = (uint8_t)USART2_RDR;  /* reading RDR clears RXNE */
        uint16_t next = (uint16_t)((head + 1u) % RING_SIZE);
        if (next == tail) {              // full
            uart_ring_drops++;            /* ring full: drop and count */
        } else {
            ring[head] = b;              // store first, then publish head
            head = next;
        }
    }
}

// USART2 115200 8N1 on PA2/PA3 with RX interrupt, plus the 1 ms SysTick. Call once from main().
void uart_init(void)
{
    RCC_IOPENR  |= 1u << 0;              /* GPIOA clock */
    RCC_APBENR1 |= 1u << 17;             /* USART2 clock */

    /* PA2, PA3 -> alternate function mode (10), AF1 */
    // MODER: PA2 = bits 5:4, PA3 = bits 7:6
    GPIOA_MODER = (GPIOA_MODER & ~((3u << 4) | (3u << 6))) | (2u << 4) | (2u << 6);
    // AFRL: PA2 = bits 11:8, PA3 = bits 15:12, AF1 = USART2
    GPIOA_AFRL  = (GPIOA_AFRL & ~((0xFu << 8) | (0xFu << 12))) | (1u << 8) | (1u << 12);

    // 16 MHz / 115200 = 138.9, rounded to 139
    USART2_BRR = (SYSCLK_HZ + UART_BAUD / 2u) / UART_BAUD;   /* 139 -> 115108 baud, 0.08% error */
    USART2_CR1 = USART_CR1_TE | USART_CR1_RE | USART_CR1_RXNEIE | USART_CR1_UE;

    NVIC_ISER0 = 1u << USART2_IRQn;

    // 16000 cycles = 1 ms, reload value is N - 1
    SYST_RVR = SYSCLK_HZ / 1000u - 1u;   /* 1 ms tick */
    SYST_CVR = 0;
    SYST_CSR = 7u;                        /* processor clock, interrupt, enable */
    // 7 = ENABLE | TICKINT | CLKSOURCE
    irq_enable();
}

// Take one byte from the ring. Returns 1 if *b was filled, 0 if empty.
int uart_read(uint8_t *b)
{
    if (tail == head) return 0;
    *b = ring[tail];
    tail = (uint16_t)((tail + 1u) % RING_SIZE);
    return 1;
}

// Blocking send, returns after the last bit has left the wire. Replies are short so
// polling is good enough. The RX interrupt still catches incoming bytes meanwhile.
void uart_write(const uint8_t *data, uint32_t len)
{
    for (uint32_t i = 0; i < len; i++) {
        while (!(USART2_ISR & USART_ISR_TXE)) { }   // wait for TDR empty
        USART2_TDR = data[i];
    }
    while (!(USART2_ISR & USART_ISR_TC)) { }        // wait for the last byte to finish
}

// Send a zero-terminated string.
void uart_puts(const char *s)
{
    while (*s) uart_write((const uint8_t *)s++, 1);
}
