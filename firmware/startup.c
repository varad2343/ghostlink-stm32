/* startup.c - vector table and Reset_Handler for the Cortex-M0+ (STM32G0B1).
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
   No clock setup: the chip runs from the 16 MHz HSI after reset. */
#include <stdint.h>

// Symbols from stm32g0b1.ld (only their addresses are used).
extern uint32_t _sidata, _sdata, _edata, _sbss, _ebss, _estack;
int main(void);

// Entry 1 of the vector table. Copies .data, clears .bss, calls main().
void Reset_Handler(void)
{
    uint32_t *src = &_sidata, *dst = &_sdata;
    while (dst < &_edata) *dst++ = *src++;          // .data flash -> RAM (empty in this project)
    for (dst = &_sbss; dst < &_ebss;) *dst++ = 0;   // .bss = 0 (ring buffer, stats, file buffer)
    main();
    for (;;) { }
}

// Any unhandled interrupt or fault ends up here.
void Default_Handler(void) { for (;;) { } }

// Weak aliases, overridden when another file defines the same name.
void NMI_Handler(void)        __attribute__((weak, alias("Default_Handler")));
void HardFault_Handler(void)  __attribute__((weak, alias("Default_Handler")));
void SVC_Handler(void)        __attribute__((weak, alias("Default_Handler")));
void PendSV_Handler(void)     __attribute__((weak, alias("Default_Handler")));
void SysTick_Handler(void)    __attribute__((weak, alias("Default_Handler")));   // real one in uart.c
void USART2_LPUART2_IRQHandler(void) __attribute__((weak, alias("Default_Handler")));   // real one in uart.c

/* 16 core entries + 32 peripheral IRQs; only USART2 (IRQ 28) is used. */
// Placed first in flash by the linker script; "used" keeps it from being garbage-collected.
// Order is fixed by the core: 0 SP, 1 reset, 2 NMI, 3 HardFault, 4-10 reserved, 11 SVCall,
// 12-13 reserved, 14 PendSV, 15 SysTick, then 16 + IRQ number.
__attribute__((section(".isr_vector"), used))
void (*const vectors[16 + 32])(void) = {
    (void (*)(void))&_estack,       // initial stack pointer
    Reset_Handler, NMI_Handler, HardFault_Handler,
    0, 0, 0, 0, 0, 0, 0,            // reserved
    SVC_Handler, 0, 0,
    PendSV_Handler, SysTick_Handler,
    [16 + 28] = USART2_LPUART2_IRQHandler,   // IRQ 28 = USART2
};
