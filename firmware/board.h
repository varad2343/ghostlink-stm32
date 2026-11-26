/* board.h - register map for the STM32G0B1RE (NUCLEO-G0B1RE), bare metal, no HAL.
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
   Addresses from RM0444. After reset the clock is HSI16, SYSCLK = PCLK = 16 MHz (never changed).
   PC -> USB -> ST-LINK VCP -> USART2 (PA2 TX, PA3 RX). Included by uart.c and led.c. */

#ifndef BOARD_H
#define BOARD_H
#include <stdint.h>

// volatile so every access really hits the register
#define REG(addr) (*(volatile uint32_t *)(addr))

/* RCC: peripheral clocks are off after reset, enable before use */
#define RCC_BASE      0x40021000u
#define RCC_IOPENR    REG(RCC_BASE + 0x34)   // GPIO port clocks (bit 0 = A, bit 2 = C)
#define RCC_APBENR1   REG(RCC_BASE + 0x3C)   // bit 0 = TIM2, bit 17 = USART2

/* GPIOA */
#define GPIOA_BASE    0x50000000u
#define GPIOA_MODER   REG(GPIOA_BASE + 0x00)  // 2 bits per pin: 00 input, 01 output, 10 AF, 11 analog
#define GPIOA_AFRL    REG(GPIOA_BASE + 0x20)  // AF number, 4 bits per pin, pins 0-7
#define GPIOA_BSRR    REG(GPIOA_BASE + 0x18)  // set/reset bits (not used)

/* GPIOC: PC13 = blue USER button B1 (pressed = low, pull-up on the board) */
// The black RESET button B2 is not a GPIO, it resets the chip directly.
#define GPIOC_BASE    0x50000800u
#define GPIOC_MODER   REG(GPIOC_BASE + 0x00)
#define GPIOC_IDR     REG(GPIOC_BASE + 0x10)  // input levels, bit n = pin n

/* USART2 (PA2 TX, PA3 RX, AF1) -> ST-LINK virtual COM port */
#define USART2_BASE   0x40004400u
#define USART2_CR1    REG(USART2_BASE + 0x00)
#define USART2_BRR    REG(USART2_BASE + 0x0C) // baud divisor
#define USART2_ISR    REG(USART2_BASE + 0x1C) // status flags
#define USART2_ICR    REG(USART2_BASE + 0x20) // write 1 to clear a flag
#define USART2_RDR    REG(USART2_BASE + 0x24)
#define USART2_TDR    REG(USART2_BASE + 0x28)

#define USART_CR1_UE     (1u << 0)  // USART enable
#define USART_CR1_RE     (1u << 2)  // receiver enable
#define USART_CR1_TE     (1u << 3)  // transmitter enable
#define USART_CR1_RXNEIE (1u << 5)  // interrupt on byte received
#define USART_ISR_ORE    (1u << 3)  // overrun: new byte arrived before the old one was read
#define USART_ISR_RXNE   (1u << 5)  // byte waiting in RDR
#define USART_ISR_TC     (1u << 6)  // transmission complete
#define USART_ISR_TXE    (1u << 7)  // TDR empty, safe to write next byte
#define USART_ICR_ORECF  (1u << 3)  // clear overrun flag

#define USART2_IRQn   28u  /* USART2_LPUART2 */
#define NVIC_ISER0    REG(0xE000E100u)   // write 1 to bit n to enable IRQ n

/* TIM2 (PWM on PA5 = onboard LED LD4, AF2 = TIM2_CH1) */
#define TIM2_BASE     0x40000000u
#define TIM2_CR1      REG(TIM2_BASE + 0x00)   // counter enable, preload
#define TIM2_EGR      REG(TIM2_BASE + 0x14)   // force an update to load PSC/ARR
#define TIM2_CCMR1    REG(TIM2_BASE + 0x18)   // channel 1 output mode (PWM)
#define TIM2_CCER     REG(TIM2_BASE + 0x20)   // channel output enable
#define TIM2_PSC      REG(TIM2_BASE + 0x28)   // clock divider = PSC + 1
#define TIM2_ARR      REG(TIM2_BASE + 0x2C)   // counter period, sets the PWM frequency
#define TIM2_CCR1     REG(TIM2_BASE + 0x34)   // output high while counter < CCR1, sets brightness

/* SysTick (1 ms clock) */
#define SYST_CSR      REG(0xE000E010u)   // enable, interrupt, clock source
#define SYST_RVR      REG(0xE000E014u)   // counts down from this to 0, then reloads
#define SYST_CVR      REG(0xE000E018u)   // any write clears the counter

#define SYSCLK_HZ     16000000u   // HSI16
#define UART_BAUD     115200u     // 8N1

// CPSID/CPSIE mask and unmask all interrupts; "memory" stops the compiler reordering across them.
static inline void irq_disable(void) { __asm volatile ("cpsid i" ::: "memory"); }
static inline void irq_enable(void)  { __asm volatile ("cpsie i" ::: "memory"); }

#endif
