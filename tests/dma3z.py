"""DMA-3Z. Non-runnable ARM sizing link, NOT a board image. Run from repo root.
Uses actual kernel C, desktop task entry points and newlib-nano. No Win32
port. The ABI shim has no scheduler, context switches, port state or startup.
Input file preload is desktop-only and excluded from the modeled target heap.
The file/stdio calls themselves remain linked. Never flash the output.
"""
import argparse, hashlib, re, subprocess as sp
from pathlib import Path
from tempfile import TemporaryDirectory
from elftools.elf.elffile import ELFFile

CC='arm-none-eabi-gcc'
LIMIT=32768
PORT=r'''
#pragma once
#include <stdint.h>
#define portTASK_FUNCTION_PROTO(fn,arg) void fn(void *arg)
#define portTASK_FUNCTION(fn,arg) void fn(void *arg)
#define portSTACK_TYPE uint32_t
#define portBASE_TYPE long
typedef uint32_t StackType_t;
typedef long BaseType_t;
typedef unsigned long UBaseType_t;
typedef uint32_t TickType_t;
#define portMAX_DELAY UINT32_MAX
#define portTICK_TYPE_IS_ATOMIC 1
#define portSTACK_GROWTH (-1)
#define portBYTE_ALIGNMENT 8
#define portTICK_PERIOD_MS ((TickType_t)1000/configTICK_RATE_HZ)
#define portYIELD() ((void)0)
#define portYIELD_FROM_ISR(x) ((void)(x))
#define portENTER_CRITICAL() ((void)0)
#define portEXIT_CRITICAL() ((void)0)
#define portDISABLE_INTERRUPTS() ((void)0)
#define portENABLE_INTERRUPTS() ((void)0)
#define portSET_INTERRUPT_MASK_FROM_ISR() 0u
#define portCLEAR_INTERRUPT_MASK_FROM_ISR(x) ((void)(x))
'''
STUB=r'''
#include "FreeRTOS.h"
#include "task.h"
_Static_assert(sizeof(StackType_t)==4 && sizeof(void*)==4,"ARM32 required");
_Static_assert(configKERNEL_PROVIDED_STATIC_MEMORY && !configSUPPORT_DYNAMIC_ALLOCATION,
               "review kernel allocation");
StackType_t *pxPortInitialiseStack(StackType_t *s,TaskFunction_t f,void *a){return s;}
BaseType_t xPortStartScheduler(void){return 0;}
void vPortEndScheduler(void){}
'''
LD=r'''
ENTRY(main)
MEMORY {
 FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 2M
 RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 256K
}
SECTIONS {
 .text : { *(.text*) *(.rodata*) *(.glue_7*) *(.init) *(.fini) *(.ARM.extab*) } > FLASH
 .ARM.exidx : { __exidx_start = .; *(.ARM.exidx*) __exidx_end = .; } > FLASH
 .data : { *(.data*) *(.sdata*) *(.got*) } > RAM AT> FLASH
 .bss (NOLOAD) : { *(.bss*) *(.sbss*) *(COMMON) . = ALIGN(8); } > RAM
 end = .; _end = .; __end__ = .;
}
'''
def require(ok,msg):
    if not ok:raise RuntimeError(msg)

def inspect(path,objects=False):
    sizes={}
    spans=[]
    ro=init=0
    with path.open('rb') as file:
        elf=ELFFile(file)
        require(elf.elfclass==32 and elf['e_machine']=='EM_ARM',path)
        for sec in elf.iter_sections():
            if not (sec['sh_flags']&2 and sec['sh_size']):continue
            a=sec['sh_addr']
            n=sec['sh_size']
            if sec['sh_flags']&1:
                spans.append((a,a+n))
                if sec['sh_type']!='SHT_NOBITS':init+=n
            elif sec['sh_type']!='SHT_NOBITS':ro+=n
        for s in elf.get_section_by_name('.symtab').iter_symbols():
            if s['st_info']['type']!='STT_OBJECT' or not s['st_size']:continue
            name=re.sub(r'\.\d+$','',s.name)
            # GCC can suffix local statics with a function name or number.
            sizes[name]=sizes.get(name,0)+s['st_size']
    if objects:
        return sum(b-a for a,b in spans)
    require(spans and all(0x20000000<=a<b<=0x20040000 for a,b in spans),'unexpected RAM layout')
    return (max(b for _,b in spans)-0x20000000+7)&~7,ro+init,sizes

def audit(tmp,cpu,mode,args,output):
    adaptive=mode!='reference'
    units=['main','dsp','classifier','calibration','statistics','anomaly','uart','ring_buffer']
    units+=['adaptive_dsp','channel_sync','overlap'] if adaptive else ['acquisition']
    common=['-mcpu='+cpu,'-mthumb','-mfloat-abi=soft']
    flags=common+['-O2','-std=c11','-fno-common','-fstack-usage','-ffunction-sections',
                  '-fdata-sections','-I'+str(tmp),'-Ifirmware','-Ivendor/include','-DRTOS',
                  '-DHP_WIN32_IDLE_STARTUP=1']
    if adaptive:
        flags+=['-DHP_ADAPTIVE_INDEPENDENT','-DDSP_EXPERIMENT','-DAUTO_SYNC',
                '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
    if mode=='fast':flags+=['-DDSP_FAST']
    objects=[]
    frames=[]
    app=kernel=0
    sources=[Path('firmware',u+'.c') for u in units]
    sources+=[Path('vendor',u+'.c') for u in ['tasks','list','queue']]+[tmp/'shim.c']
    for src in sources:
        obj=tmp/(src.stem+'.o')
        if obj.with_suffix('.su').exists():obj.with_suffix('.su').unlink()
        sp.run([CC,*flags,'-c',src,'-o',obj],check=True)
        objects.append(obj)
        if src.parent==Path('vendor'):kernel+=inspect(obj,True)
        elif src.parent==Path('firmware'):app+=inspect(obj,True)
        su=obj.with_suffix('.su')
        for line in su.read_text().splitlines():
            if not line.strip():continue
            label,n,kind=line.rsplit('\t',2)
            frames.append((int(n),src.stem+'.'+label.rsplit(':',1)[-1],kind))
    prefix=output/(cpu+'-'+mode)
    image=tmp/'layout.elf'
    roots=['main','xTaskIncrementTick','vTaskSwitchContext','vApplicationIdleHook']
    if adaptive:roots.append('vApplicationTickHook')
    link=[CC,*common,'--specs=nano.specs','-nostdlib','-Wl,--gc-sections','-T',tmp/'layout.ld',
          '-Wl,-Map='+str(prefix.with_suffix('.map')),*['-Wl,-u,'+s for s in roots],
          *objects,'-Wl,--start-group','-lgcc','-lc','-lnosys','-Wl,--end-group','-o',image]
    result=sp.run(link,capture_output=True,text=True)
    prefix.with_suffix('.log').write_text(result.stdout+result.stderr)
    require(result.returncode==0,result.stderr[-2400:])
    names=sp.check_output(['arm-none-eabi-nm',image],text=True)
    floats=re.findall(r'\b(__aeabi_(?:[fd]\w+|u?[il]2[fd])|_dtoa_r)\b',names)
    require(not floats,('floating-point code linked',floats[:4]))
    print('Float helpers in linked image:',len(floats))
    rw,rom,syms=inspect(image)
    def size(key):
        return sum(v for k,v in syms.items() if k==key or k.endswith('.'+key))
    for key,n in [('dma',2048),('ring',4096),('tx',4096),('stacks',4608),
                  ('uxIdleTaskStack',1024),('slots',2328 if adaptive else 0)]:
        require(size(key)==n,(key,size(key),n))
    require(size('xIdleTaskTCB')>0 and size('control')==3*size('xIdleTaskTCB'),'TCB count')
    print('\n',cpu,mode,flush=True)
    print('Object RW before link: app',app,'kernel',kernel,'(separate diagnostic, do not add)')
    print('Already in linked static RAM:',{k:size(k) for k in
          ['dma','ring','tx','slots','stats','stacks','control','uxIdleTaskStack','xIdleTaskTCB']})
    total=rw+args.isr+args.heap
    print('Linked static RAM',rw,'+ ISR/MSP reserve',args.isr,'+ libc heap reserve',args.heap,
          '= modeled',total,'margin',LIMIT-total,'loaded section bytes incl data initializers',rom)
    require(frames,'Missing stack report')
    require(any('vApplicationTickHook' in f for _,f,_ in frames)==adaptive,'Unexpected tick hook in stack report')
    print('Largest individual object frames excluding callees:',sorted(frames,reverse=True)[:5])
    print('App task frames only:',[(name,n,kind) for n,name,kind in frames
          if any(t in name for t in ('Classify_Task','Telemetry_Task','Pulse_ISR_Task','vApplicationTickHook'))])
    prefix.with_suffix('.frames').write_text(''.join(f'{n} {name} {kind}\n' for n,name,kind in sorted(frames,reverse=True)))
    return total

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--isr',type=int,default=2048,help='assumed MSP/interrupt stack in bytes')
    p.add_argument('--heap',type=int,default=4096,help='assumed C heap incl dynamic stdio buffers')
    args=p.parse_args()
    require(all(x>=0 and x%8==0 for x in [args.isr,args.heap]),'use nonnegative 8-byte aligned reserves')
    print(sp.check_output([CC,'--version'],text=True).splitlines()[0])
    print('HEAD',sp.check_output(['git','rev-parse','HEAD'],text=True).strip())
    h=hashlib.sha256()
    for folder in ('firmware','vendor'):
        for f in sorted(Path(folder).rglob('*')):
            if f.suffix in ('.h','.c','.inc'):
                h.update(f.as_posix().encode()+b'\0'+f.read_bytes().replace(b'\r\n',b'\n')+b'\0')
    print('Source tree SHA256',h.hexdigest())
    from tempfile import mkdtemp
    Path('build').mkdir(exist_ok=True)
    output=Path(mkdtemp(dir='build',prefix='dma3z_')).resolve()
    print('Maps, frames and linker logs:',output,flush=True)
    print('ARM32 layout shim only. No executable board port or startup. Link uses newlib-nano.')
    print('MSP and heap are assumptions, not high-water measurements. Host input allocation excluded.')
    totals=[]
    with TemporaryDirectory(prefix='hp3z_') as d:
        tmp=Path(d)
        for name,data in [('portmacro.h',PORT),('shim.c',STUB),('layout.ld',LD)]:
            (tmp/name).write_text(data)
        for cpu in ['cortex-m4','cortex-m7']:
            for mode in ['reference','standard','fast']:
                totals.append(audit(tmp,cpu,mode,args,output))
    print('Largest modeled subtotal',max(totals),'limit strictly below',LIMIT)
    print('Excludes actual port, vector table, drivers and startup. No final SRAM or stack certification.')
    if max(totals)>=LIMIT:raise SystemExit('One or more modeled budgets reach or exceed 32 KiB')

if __name__=='__main__':main()
