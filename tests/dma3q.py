"""DMA-3Q. Attribute unchanged DMA-3O FAST code to source lines using DWARF 4.
Run from repo root with tests/dma3o.py and tests/dma3p.py present.
Line attribution is approximate under optimization. All values are hook counts.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
import csv, subprocess as sp
import dma3o as o
import dma3p as p

def sections(path):
    with path.open('rb') as f:
        return [(s.name,s['sh_addr'],s.data()) for s in o.ELFFile(f).iter_sections()
                if s['sh_flags']&2 and s['sh_type']!='SHT_NOBITS' and s['sh_size']]

def lines(path):
    mapping={}
    with path.open('rb') as f:
        elf=o.ELFFile(f)
        dwarf=elf.get_dwarf_info()
        for cu in dwarf.iter_CUs():
            prog=dwarf.line_program_for_CU(cu)
            if prog is None:continue
            prev=None
            for entry in prog.get_entries():
                state=entry.state
                if state is None:continue
                if prev and prev.line and prev.file and state.address>prev.address:
                    name=prog['file_entry'][prev.file-1].name.decode(errors='replace').replace(chr(92),'/').split('/')[-1]
                    if name=='profile.c' or (Path('firmware')/name).is_file():
                        for addr in range(prev.address,state.address,2):
                            mapping[addr]=(name,prev.line)
                prev=None if state.end_sequence else state
    o.require(mapping,'No DWARF source lines')
    return mapping

def measure(tmp,cpu,flags,writer):
    path=tmp/'profile.elf'
    o.build_arm(tmp,flags,cpu)
    original=sections(path)
    o.build_arm(tmp,['-g','-gdwarf-4',*flags],cpu)
    o.require(original==sections(path),'Allocated code/data changed under -g. Stop for review.')
    line=lines(path)
    default_load=p.load
    def mapped(*args):
        em,syms,owners=default_load(*args)
        return em,syms,{a:line.get(a,('unmapped',0)) for a in owners}
    print(cpu,'DSP_FAST allocated bytes identical with and without debug info')
    for case,data,n in o.fixtures():
        raw,costs,total=o.run_arm(tmp,cpu,data)
        try:
            p.load=mapped
            result,second,counts=p.trace(tmp,cpu,data)
        finally:
            p.load=default_load
        o.require(result==raw and costs==second and total==n,(cpu,case,'trace mismatch'))
        for phase,den,c in [('capture',len(data)//4,counts[1]),('classify',len(data)//1024,counts[2])]:
            if '<unmapped>' in c:c['unmapped',0]+=c.pop('<unmapped>')
            count=sum(c.values())
            files=Counter()
            for (name,num),hits in c.most_common():
                files[name]+=hits
                writer.writerow([cpu,case,phase,name,num,hits,den,round(hits/den,4),round(hits*100/count,3)])
            print(case,phase,round(count/den,2),'by file',', '.join(f'{k} {v*100/count:.1f}%' for k,v in files.most_common(6)),flush=True)
            if (case in ('quiet','20k') and phase=='capture') or (case=='doublets' and phase=='classify'):
                for (name,num),hits in c.most_common(8):
                    print(f'  {name}:{num} {hits/den:.2f} ({100*hits/count:.1f}%)')

def main():
    print(sp.check_output(['arm-none-eabi-gcc','--version'],text=True).splitlines()[0])
    Path('build').mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='hp3q_') as folder:
        tmp=Path(folder)
        (tmp/'profile.c').write_text(o.C)
        (tmp/'link.ld').write_text(o.LD)
        fw=Path('firmware').resolve()
        flags=['-O2','-std=c11','-ffunction-sections','-fdata-sections','-I'+str(fw),
               '-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC','-DSHARED_GUARD',
               '-DOVERLAP','-DWAVE_SLOTS=3','-DDSP_FAST','profile.c']+[str(fw/(s+'.c')) for s in o.UNITS]
        with (tmp/'lines.csv').open('w',newline='') as output:
            writer=csv.writer(output)
            writer.writerow('cpu case phase file line hooks units hooks_per_unit share_pct'.split())
            for cpu in ('cortex-m4','cortex-m7'):measure(tmp,cpu,flags,writer)
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir='build',prefix='dma3q_',suffix='.csv',delete=False) as out:
            out.write((tmp/'lines.csv').read_bytes())
        print('DMA-3Q PASS. Capture per pair, classify per half. Optimized line associations are approximate.')
        print('CSV',out.name)

if __name__=='__main__':main()
