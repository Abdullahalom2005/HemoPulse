#include <stdint.h>
extern uint32_t _stack, _sidata, _sdata, _edata, _sbss, _ebss;
extern int main(void);
extern void vPortSVCHandler(void), xPortPendSVHandler(void), xPortSysTickHandler(void);
static void halt(void){ for(;;){} }
static void reset(void){
    uint32_t *src=&_sidata;
    for(uint32_t *p=&_sdata;p<&_edata;) *p++=*src++;
    for(uint32_t *p=&_sbss;p<&_ebss;) *p++=0;
    (void)main();
    halt();
}
__attribute__((section(".vectors"),used))
void (*const vectors[16])(void)={
    (void (*)(void))&_stack,reset,halt,halt,halt,halt,halt,0,0,0,0,
    vPortSVCHandler,halt,0,xPortPendSVHandler,xPortSysTickHandler
};
