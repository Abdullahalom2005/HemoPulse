"""Attribute the DMA-3O instruction hooks by ELF function without rebuilding the C wrapper.
Run from repository root. Keep tests/dma3o.py beside this file.
Inlined code counts toward its enclosing function. Counts are not cycles.
"""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess as sp, struct
import dma3o as base
from dma3o import ac, u, ELFFile, require

def load(path,cpu):
    em=u.Uc(u.UC_ARCH_ARM,u.UC_MODE_THUMB|u.UC_MODE_MCLASS)
    em.ctl_set_cpu_model(ac.UC_CPU_ARM_CORTEX_M4 if cpu=='cortex-m4' else ac.UC_CPU_ARM_CORTEX_M7)
    em.mem_map(0x10000,0x30000)
    em.mem_map(0x20000000,0x20000)
    em.reg_write(ac.UC_ARM_REG_SP,0x2001fff0)
    names,owner={},{}
    with path.open('rb') as f:
        elf=ELFFile(f)
        for sec in elf.iter_sections():
            if sec['sh_flags']&2 and sec['sh_type']!='SHT_NOBITS' and sec['sh_size']:
                em.mem_write(sec['sh_addr'],sec.data())
        for s in elf.get_section_by_name('.symtab').iter_symbols():
            names[s.name]=s['st_value']
            if s['st_info']['type']=='STT_FUNC' and s['st_shndx']!='SHN_UNDEF':
                start=s['st_value']&~1
                for addr in range(start,start+s['st_size'],2):
                    owner.setdefault(addr,s.name)
    return em,names,owner

def trace(tmp,cpu,data):
    em,sym,owner=load(tmp/'profile.elf',cpu)
    stop=0x3f000
    totals=[Counter() for _ in base.PHASES]
    hist=Counter()
    def tick(machine,addr,size,user):
        hist[owner.get(addr,'<unmapped>')]+=1
    em.hook_add(u.UC_HOOK_CODE,tick)
    report=bytearray()
    costs=[]
    for pos in range(0,len(data),1024):
        em.mem_write(sym['input_half'],data[pos:pos+1024])
        half=[]
        for idx,fn in enumerate(base.PHASES):
            hist.clear()
            em.reg_write(ac.UC_ARM_REG_LR,stop|1)
            em.emu_start(sym[fn]|1,stop,count=1000000)
            require(em.reg_read(ac.UC_ARM_REG_PC)==stop and em.reg_read(ac.UC_ARM_REG_R0)==1,fn)
            totals[idx].update(hist)
            half.append(sum(hist.values()))
        costs.append(tuple(half[1:3]))
        header=em.mem_read(sym['report'],32)
        n=struct.unpack_from('<I',header)[0]
        require(n<=8,'invalid event count')
        report.extend(header)
        if n:report.extend(em.mem_read(sym['result'],32*n))
    return report,costs,totals

def show(label,hist,den):
    total=sum(hist.values())
    print(' ',label,'total',total,'per unit',round(total/den,2))
    for name,n in hist.most_common(12):
        print(f'    {name:31} {n/den:9.2f} {100*n/total:6.2f}%')
    other=total-sum(n for _,n in hist.most_common(12))
    if other:print('    remaining hooks',other)

def main(tmp):
    previous={}
    original=base.run_arm
    def detailed(folder,cpu,data):
        name=next(k for k,buf,_ in cases if buf==data)
        expected,costs,events=original(folder,cpu,data)
        report,measured,totals=trace(folder,cpu,data)
        require(report==expected and measured==costs,(cpu,name,'DMA-3O trace disagreement'))
        print(cpu,name,'FAST' if (cpu,name) in previous else 'STANDARD',flush=True)
        show('capture hooks per pair',totals[1],len(data)//4)
        if name in ('doublets','20k'):
            show('classification hooks per half',totals[2],len(data)//1024)
        previous[cpu,name]=True
        return expected,costs,events
    cases=list(base.fixtures())
    base.run_arm=detailed
    try:
        base.main(tmp)
    finally:
        base.run_arm=original
    print('DMA-3P PASS. All attributed phase totals agree with DMA-3O.')
    print('ELF owners include inlined code. No scheduler, UART or cycle measurements.')

if __name__=='__main__':
    print(sp.check_output(['arm-none-eabi-gcc','--version'],text=True).splitlines()[0],u.__version__)
    with TemporaryDirectory(prefix='hp3p_') as d:main(Path(d).resolve())
