"""Optional ARM GNU audit and Windows timing of the submission kernels."""
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT
from generate import generate
from overlap_challenge import generate as overlaps

sys.path.insert(0,str(ROOT))
from build import BASE, OPTIONS, RELEASE, sources, run

def output(*cmd):
    return subprocess.check_output(cmd,text=True)

def main():
    os.chdir(ROOT)
    build=ROOT/'build'
    build.mkdir(exist_ok=True)
    run('gcc',*BASE,*OPTIONS,'-DHP_RELEASE','tests/cost.c',*sources(RELEASE),'-o','build/cost.exe')
    with (build/'cost.csv').open('w',newline='') as f, TemporaryDirectory(dir=build) as tmp:
        w=csv.writer(f)
        w.writerow('case stage calls mean_ns p99_ns peak_ns stage2 windows mean2_ns p99_2_ns peak2_ns compute_pct events'.split())
        try:
            os.chdir(tmp)
            Path('build').mkdir()
            for name in ('steady','burst','triple'):
                path=Path('build/input.bin')
                if name=='triple':path.write_bytes(overlaps(name,81733,1000)[0])
                else:generate(name,2,4993,16)
                row=output(build/'cost.exe',path).strip().split(',')
                row[-2]=int(row[-2])/100
                w.writerow([name,*row])
        finally:
            os.chdir(ROOT)
    with (build/'arm.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('core text data bss max_frame function'.split())
        for core in ('cortex-m4','cortex-m7'):
            objects=[]
            frames=[]
            for unit in RELEASE:
                obj=build/(core+'_'+unit+'.o')
                run('arm-none-eabi-gcc',*BASE,*OPTIONS,'-mcpu='+core,'-mthumb','-mfloat-abi=soft',
                    '-DHP_RELEASE','-fstack-usage','-c',*sources([unit]),'-o',obj)
                objects.append(obj)
                for line in obj.with_suffix('.su').read_text().splitlines():
                    name,size,*_=line.split(chr(9))
                    frames.append((int(size),name.split(':')[-1]))
            combined=build/(core+'.o')
            run('arm-none-eabi-ld','-r',*objects,'-o',combined)
            listing=output('arm-none-eabi-objdump','-dr',combined)
            assert not re.search(r'__aeabi_(?:[fd]|[uil]+2[fd])|\s+v(?:mov|add|sub|div|mul|ldr|str|cvt)\.',listing)
            sizes=output('arm-none-eabi-size',combined).splitlines()[-1].split()
            w.writerow([core,*sizes[:3],*max(frames)])

if __name__=='__main__':main()
