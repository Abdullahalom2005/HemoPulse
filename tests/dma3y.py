"""DMA-3Y. Run from repo root. Reuse DMA-3O workloads, linker and phase wrappers.
Unicorn code hooks count emulated instructions, including call bodies, not cycles.
No RTOS, input copy, UART drain, contention, queueing delay or WCET proof.
"""
from pathlib import Path
import csv, runpy, struct, subprocess as sp, tempfile
import unicorn as u
from unicorn import arm_const as ac
from elftools.elf.elffile import ELFFile

api=runpy.run_path('tests/dma3o.py')
check=api['require']

def profile(tmp,cpu,data):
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
    entry=names['decide'] & ~1
    counter=0
    ret=None
    start=0
    calls=[]
    def hook(machine,pc,size,user):
        nonlocal counter,ret,start
        # Stop before counting the caller's next instruction. Includes nested
        # functions and tail calls without inserting any C instrumentation.
        if pc==ret:
            calls.append(counter-start)
            ret=None
        if pc==entry:
            check(ret is None,'recursive decide')
            ret=machine.reg_read(ac.UC_ARM_REG_LR)&~1
            start=counter
        counter+=1
    em.hook_add(u.UC_HOOK_CODE,hook)
    def invoke(name):
        nonlocal counter
        counter=0
        em.reg_write(ac.UC_ARM_REG_LR,stop|1)
        em.emu_start(names[name]|1,stop,count=1000000)
        check(em.reg_read(ac.UC_ARM_REG_PC)==stop and em.reg_read(ac.UC_ARM_REG_R0)==1,name)
        check(ret is None,'missing decide return')
        return counter
    records=bytearray()
    halves=[]
    for i in range(0,len(data),1024):
        calls.clear()
        em.mem_write(names['input_half'],data[i:i+1024])
        _,cap,cls,_=[invoke(x) for x in api['PHASES']]
        hdr=em.mem_read(names['report'],32)
        n,loss,tx,skip,active,fault,flags,total=struct.unpack('<8I',hdr)
        check(n<=8 and not(loss or tx or skip or fault),(i,loss,tx,skip,fault))
        check(len(calls)==n and sum(calls)<=cls and all(c>0 for c in calls),(i,n,calls,cls))
        records.extend(hdr)
        if n:records.extend(em.mem_read(names['result'],32*n))
        halves.append((cap,cls,calls.copy()))
    check(not active and total==sum(len(h[2]) for h in halves),'EOF or count mismatch')
    return records,halves

def run(tmp,out):
    fw=Path('firmware').resolve()
    cases=list(api['fixtures']())
    check(all(len(data)==8192 for _,data,_ in cases),'review new fixture lengths')
    (tmp/'link.ld').write_text(api['LD'])
    standard={}
    for mode in ('reference','standard','fast'):
        code=api['C']
        flags=['-O2','-std=c11','-ffunction-sections','-fdata-sections','-I'+str(fw)]
        if mode=='reference':
            check(code.count('overlap_skipped()')==1,'review reference wrapper')
            code=code.replace('overlap_skipped()','0')
            units='acquisition dsp calibration classifier statistics anomaly uart ring_buffer'.split()
        else:
            flags+=['-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC','-DSHARED_GUARD',
                    '-DOVERLAP','-DWAVE_SLOTS=3']
            if mode=='fast':flags+=['-DDSP_FAST']
            units=api['UNITS']
        (tmp/'profile.c').write_text(code)
        flags+=['profile.c']+[str(fw/(x+'.c')) for x in units]
        sp.run(['gcc',*flags,'-o','native.exe'],cwd=tmp,check=True)
        native={}
        for name,data,expected in cases:
            (tmp/'in.bin').write_bytes(data)
            sp.run([tmp/'native.exe'],cwd=tmp,check=True,timeout=15)
            raw=(tmp/'out.bin').read_bytes()
            native[name]=raw
            if mode!='reference':
                check(len(raw)==256+expected*32 and standard.setdefault(name,raw)==raw,(mode,name))
        for cpu in ('cortex-m4','cortex-m7'):
            api['build_arm'](tmp,flags,cpu)
            print(cpu,mode,'hooks, 8 halves. L2 includes split, decide, stats and TX enqueue where enabled.')
            print('case        E cap/pair capMax L2max/half L2/Eavg decideAvg decideMax')
            for name,data,expected in cases:
                raw,halves=profile(tmp,cpu,data)
                check(raw==native[name],(mode,cpu,name,'ARM/native mismatch'))
                calls=[v for _,_,a in halves for v in a]
                n=len(calls)
                cap=sum(h[0] for h in halves)/2048
                peak=max(h[0] for h in halves)
                l2=sum(h[1] for h in halves)
                top=max(h[1] for h in halves)
                avg=lambda x:f'{x/n:.1f}' if n else '-'
                print(f'{name:9} {n:3} {cap:8.2f} {peak:6} {top:10} {avg(l2):>7} {avg(sum(calls)):>9} {max(calls,default="-"):>9}',flush=True)
                for j,(a,b,values) in enumerate(halves):
                    out.writerow([cpu,mode,name,j,a,b,len(values),' '.join(map(str,values))])

if __name__=='__main__':
    print(sp.check_output(['arm-none-eabi-gcc','--version'],text=True).splitlines()[0],u.__version__)
    Path('build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='hp3y_') as folder:
        with tempfile.NamedTemporaryFile(mode='w',dir='build',prefix='dma3y_',suffix='.csv',newline='',delete=False) as f:
            writer=csv.writer(f)
            writer.writerow(['cpu','mode','case','half','capture_hooks','layer2_hooks','events','decide_hooks_in_order'])
            run(Path(folder).resolve(),writer)
    print('DMA-3Y PASS, ARM/native within each variant. Compare event counts separately.')
    print('1 CPI estimate budgets at 80/480 MHz: 16/96 per pair, 4096/24576 per half, 1200/7200 per decision.')
    print('CSV',f.name)
