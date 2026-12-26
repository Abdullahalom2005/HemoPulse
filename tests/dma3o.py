"""ARM instruction hooks vs native adaptive replay. Run from project root.
No RTOS, physical DMA, serial transmission or cycle timing model.
Requires gcc, arm-none-eabi-gcc, pyelftools and unicorn 2.1.4.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess as sp, runpy, struct, statistics, unicorn as u
from unicorn import arm_const as ac
from elftools.elf.elffile import ELFFile
C=r'''
#define main replay_entry
#include "main.c"
#undef main
_Static_assert(sizeof(Event)==32,"Event layout");
Sample input_half[256];
unsigned report[8];
Event result[8];
__attribute__((noinline)) int acquire_half(void){
    Sample *dest=dma_begin(produced);
    if(!dest)return 0;
    for(unsigned i=0;i<256;i++)dest[i]=input_half[i];
    return dma_complete(produced,256);
}
__attribute__((noinline)) int process_half(void){return dma_consume(consumed);}
__attribute__((noinline)) int classify_half(void){Classify_Task(NULL);return 1;}
__attribute__((noinline)) int collect_half(void){
    unsigned n=put-get;
    if(n>8)return 0;
    for(unsigned j=0;j<n;j++){result[j]=tx[get%HP_CAPACITY];WRITE(get,get+1);}
    report[0]=n; report[1]=lost; report[2]=txlost; report[3]=overlap_skipped();
    report[4]=active; report[5]=fault; report[6]=stats.flags; report[7]=stats.total;
    return 1;
}
#ifndef BARE
int main(void){
    FILE *infile=fopen("in.bin","rb"),*outf=fopen("out.bin","wb");
    if(!infile||!outf)return 2;
    while(fread(input_half,1,sizeof input_half,infile)==sizeof input_half){
        if(!acquire_half()||!process_half()||!classify_half()||!collect_half())return 3;
        if(fwrite(report,1,32,outf)!=32||fwrite(result,32,report[0],outf)!=report[0])return 4;
    }
    return ferror(infile)||fclose(outf);
}
#endif
'''
LD='''ENTRY(process_half)
SECTIONS {
 . = 0x10000;
 .text : { *(.text*) *(.rodata*) }
 .ARM.exidx : { *(.ARM.exidx*) }
 . = 0x20000000;
 .data : { *(.data*) }
 .bss : { *(.bss*) *(COMMON) }
}'''
PHASES=['acquire_half','process_half','classify_half','collect_half']
UNITS='adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()
def require(ok,msg):
    if not ok:raise ValueError(msg)

def fixtures():
    stream=runpy.run_path('tests/dma3j.py')['stream']
    q=struct.pack('<HH',512,512)
    for name,count,spacing,pair in [('quiet',0,500,False),('10k',4,500,False),
                                    ('20k',8,250,False),('doublets',8,250,True)]:
        data=stream(count,spacing,30,pair)
        yield name,bytes((data+q*2048)[:8192]),count*(1+int(pair))
    yield 'wide',q*400+struct.pack('<HH',1952,1448)*100+q*1548,1

def build_arm(tmp,flags,cpu):
    sp.run(['arm-none-eabi-gcc','-mthumb','-mcpu='+cpu,'-mfloat-abi=soft','-DBARE',
            *flags,'-nostdlib','-Wl,--gc-sections',*['-Wl,-u,'+x for x in PHASES],
            '-Tlink.ld','-Wl,--start-group','-lgcc','-lc','-lnosys','-Wl,--end-group',
            '-o','profile.elf'],cwd=tmp,check=True)

def run_arm(tmp,cpu,data):
    em=u.Uc(u.UC_ARCH_ARM,u.UC_MODE_THUMB|u.UC_MODE_MCLASS)
    em.ctl_set_cpu_model(ac.UC_CPU_ARM_CORTEX_M4 if cpu=='cortex-m4' else ac.UC_CPU_ARM_CORTEX_M7)
    stop=0x3f000
    em.mem_map(0x10000,0x30000)
    em.mem_map(0x20000000,0x20000)
    with (tmp/'profile.elf').open('rb') as f:
        elf=ELFFile(f)
        names={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
        for sec in elf.iter_sections():
            if sec['sh_flags']&2 and sec['sh_type']!='SHT_NOBITS' and sec['sh_size']:
                em.mem_write(sec['sh_addr'],sec.data())
    em.reg_write(ac.UC_ARM_REG_SP,0x2001fff0)
    count=[0]
    def tick(*args):count[0]+=1
    em.hook_add(u.UC_HOOK_CODE,tick)
    def invoke(fn):
        count[0]=0
        em.reg_write(ac.UC_ARM_REG_LR,stop|1)
        em.emu_start(names[fn]|1,stop,count=1000000)
        require(em.reg_read(ac.UC_ARM_REG_PC)==stop and em.reg_read(ac.UC_ARM_REG_R0)==1,fn)
        return count[0]
    records=bytearray()
    costs=[]
    for pos in range(0,len(data),1024):
        em.mem_write(names['input_half'],data[pos:pos+1024])
        _,cap,cls,_=[invoke(fn) for fn in PHASES]
        hdr=em.mem_read(names['report'],32)
        n,lost,tx,skip,active,fault,flags,total=struct.unpack('<8I',hdr)
        require(n<=8 and not(lost or tx or skip or fault),(pos,n,lost,tx,skip,fault))
        records.extend(hdr)
        if n:records.extend(em.mem_read(names['result'],32*n))
        costs.append((cap,cls))
    require(not active,'active at EOF')
    return records,costs,total

def main(tmp):
    fw=Path('firmware').resolve()
    (tmp/'profile.c').write_text(C)
    (tmp/'link.ld').write_text(LD)
    baseline={}
    for fast in (False,True):
        flags=['-O2','-std=c11','-ffunction-sections','-fdata-sections','-I'+str(fw),
               '-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC','-DSHARED_GUARD',
               '-DOVERLAP','-DWAVE_SLOTS=3']+(['-DDSP_FAST'] if fast else [])
        flags+=['profile.c']+[str(fw/(s+'.c')) for s in UNITS]
        sp.run(['gcc',*flags,'-o','native.exe'],cwd=tmp,check=True)
        cases=list(fixtures())
        for name,data,n in cases:
            (tmp/'in.bin').write_bytes(data)
            sp.run([tmp/'native.exe'],cwd=tmp,check=True,timeout=10)
            raw=(tmp/'out.bin').read_bytes()
            require(len(raw)==8*32+n*32,(name,'unexpected native count'))
            require(baseline.setdefault(name,raw)==raw,(name,'native fast mismatch'))
        for cpu in ('cortex-m4','cortex-m7'):
            build_arm(tmp,flags,cpu)
            print(cpu,'FAST' if fast else 'STANDARD','8 halves each',flush=True)
            print('case       E   cap/pair  capMax  classifyMax/half  cap reduction')
            for name,data,n in cases:
                raw,costs,total=run_arm(tmp,cpu,data)
                require(total==n and raw==baseline[name],(cpu,name,fast,'event/status mismatch'))
                cap,cls=zip(*costs)
                mean=statistics.mean(cap)/256
                base=baseline.setdefault((cpu,name),mean)
                print(f'{name:9} {n:2} {mean:10.2f} {max(cap):7} {max(cls):17} {100*(1-mean/base):10.2f}%',flush=True)
    print('DMA-3O PASS. Event bytes and status match. Hooks include wrappers.')
    print('Capture includes synchronization. Classification includes stats and TX enqueue.')
    print('Excludes input copy, output drain and scheduling. No cycle or deadline claim.')

if __name__=='__main__':
    print(sp.check_output(['arm-none-eabi-gcc','--version'],text=True).splitlines()[0], 'Unicorn',u.__version__)
    with TemporaryDirectory(prefix='hp3o_') as d:main(Path(d).resolve())
