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

def schedule(trace,hold=0,tx_hold=0):
    """Periodic DMA releases preempt classification. Slots held through batch completion.
    TX drains instantaneously when enabled. All times are in ns.
    """
    from collections import deque
    tasks=deque()
    late=misses=slots=peak=tx=tx_peak=latency=0
    for i,(capture,work,windows,events) in enumerate(trace):
        now=i*51200+late+capture
        deadline=(i+1)*51200
        late=max(0,now-deadline)
        misses+=int(late>0)
        if windows:
            tasks.append([work,windows,events,i*51200])
            slots+=windows
            peak=max(peak,slots)
        if i>=tx_hold:tx=0
        if i<hold:continue
        while tasks and now<deadline:
            job=tasks[0]
            run=min(job[0],deadline-now)
            job[0]-=run
            now+=run
            if job[0]:break
            tasks.popleft()
            slots-=job[1]
            tx+=job[2]
            tx_peak=max(tx_peak,tx)
            latency=max(latency,now-job[3])
    return misses,peak,tx_peak,latency,slots

def main():
    os.chdir(ROOT)
    build=ROOT/'build'
    build.mkdir(exist_ok=True)
    run('gcc',*BASE,*OPTIONS,'-DHP_RELEASE','-O3','tests/cost.c',*sources(RELEASE),'-o','build/cost.exe')
    pacing=[]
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
                row=output(build/'cost.exe',path,'trace.csv').strip().split(',')
                trace=[tuple(map(int,line.split(','))) for line in Path('trace.csv').read_text().splitlines()]
                assert sum(x[3] for x in trace)==int(row[-1])
                pacing.append([name,*schedule(trace)])
                if name=='burst':
                    for label,delay,tx in [('short',2,0),('blocked',12,0),('tx',0,160)]:
                        pacing.append([label,*schedule(trace,delay,tx)])
                row[-2]=int(row[-2])/100
                w.writerow([name,*row])
        finally:
            os.chdir(ROOT)
    with (build/'pacing.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('case dma_misses slots_required tx_required max_completion_ns outstanding'.split())
        w.writerows(pacing)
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
