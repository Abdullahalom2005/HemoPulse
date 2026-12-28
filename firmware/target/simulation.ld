/* Cortex-M simulation only. Static tasks plus a separate exception stack. */
MEMORY {
    FLASH (rx) : ORIGIN = 0, LENGTH = 256K
    SRAM (rwx) : ORIGIN = 0x20000000, LENGTH = 32K
}
SECTIONS {
    .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) . = ALIGN(4); } > FLASH
    .ARM.exidx : { *(.ARM.exidx*) } > FLASH
    .data : {
        _sdata = .; *(.data*) . = ALIGN(4); _edata = .;
    } > SRAM AT> FLASH
    _sidata = LOADADDR(.data);
    .bss (NOLOAD) : {
        _sbss = .; *(.bss*) *(COMMON) . = ALIGN(8); _ebss = .;
    } > SRAM
    .msp (NOLOAD) : { . += 2048; _stack = .; } > SRAM
    ASSERT(_stack < ORIGIN(SRAM) + LENGTH(SRAM), "SRAM budget exceeded")
}
