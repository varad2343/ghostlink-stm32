/* stm32g0b1.ld - linker script for the STM32G0B1RE (512 KB flash, 144 KB SRAM).
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
   startup.c uses _estack, _sidata, _sdata, _edata, _sbss, _ebss from here. */

MEMORY
{
  FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 512K
  RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 144K
}
/* Initial stack pointer = end of RAM, stack grows down. */
_estack = ORIGIN(RAM) + LENGTH(RAM);

SECTIONS
{
  /* Vector table at the start of flash, KEEP so gc-sections does not drop it. */
  .isr_vector : { KEEP(*(.isr_vector)) } > FLASH
  /* Code and read-only data (string literals). */
  .text : { *(.text*) *(.rodata*) . = ALIGN(4); } > FLASH
  /* Load address of .data initial values in flash (copied to RAM by startup.c). */
  _sidata = LOADADDR(.data);
  .data : { _sdata = .; *(.data*) . = ALIGN(4); _edata = .; } > RAM AT > FLASH
  /* Zero-initialised variables, cleared by startup.c. The 16 KB file buffer is here. */
  .bss  : { _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; } > RAM
}
