"""Run from the extracted HemoPulse folder after python build.py check.
The CSV goes in build/. Synthetic diagnostics only, no scoring data.
"""
import csv
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

root=Path.cwd()
sys.path.insert(0,str(root/'dashboard'))
from uart_decoder import decode

def pair(z,s):
    return struct.pack('<HH',512+z,512+s)

q=pair(0,0)
w=pair(32,37)
r=pair(1440,936)

def cases():
    yield 'example',q*240+r*20+q*252
    yield 'quiet-4999',q*4999
    yield 'other-5000',pair(1,1)*5000
    yield 'other-5001',pair(1,1)*5001
    yield 'quiet-5000',q*5000
    yield 'quiet-5001',q*5001
    yield 'phase-sweep',b''.join(q*128+w*42+q*40+w*20+q*283 for _ in range(256))
    import random
    rng=random.Random(3527)
    yield 'noisy-42',b''.join(pair(a+rng.randint(-1,1),b+rng.randint(-1,1))
        for _ in range(128) for a,b in ([(0,0)]*140+[(32,37)]*42+[(0,0)]*330))
    for phase in (155,244):
        for width in (92,93,156,157):
            yield f'edge-{phase}-{width}',q*phase+r*width+q*128
    yield 'four-slots',(q*20+r*20)*4+q*80
    for width in (20,38,41,42,43,52,80,96):
        yield f'weak-{width}',q*128+w*width+q*128
    for width in (20,38,92,93,96,156,157,160):
        yield f'strong-{width}',q*128+r*width+q*128
    for gap in (40,80,120,160,200,250,320,400,500):
        for width in (0,41,42,52):
            yield f'follow-{width}-{gap}',q*128+w*width+q*gap+w*20+q*128
    yield 'strong-after-weak',q*128+w*52+q*120+r*20+q*128

def main():
    dest=root/'build/review.csv'
    with TemporaryDirectory() as folder, dest.open('w',newline='') as f:
        path=Path(folder)/'adc.bin'
        writer=csv.writer(f)
        writer.writerow('case,pairs,program,exit,status,flags,depth,lost,events,kinds,raw_rbc,raw_plt,uart'.split(','))
        for name,data in cases():
            path.write_bytes(data)
            first=None
            for app in ('replay','behavior','hemopulse'):
                p=subprocess.run([root/'build'/(app+'.exe'),path],capture_output=True,timeout=30)
                rows=decode(p.stdout,strict=True)
                if first is None:first=(p.returncode,p.stdout)
                if first!=(p.returncode,p.stdout):raise RuntimeError((name,app,'mismatch'))
                t=next(a for a in rows if a[0] in ('S','F'))
                ev=[str(a[2]) for a in rows if a[0]=='E']
                writer.writerow([name,len(data)//4,app,p.returncode,*t[:4],len(ev),' '.join(ev),
                                 *(t[6:8] if t[0]=='S' else ['','']),' | '.join(p.stdout.decode().splitlines())])
            failed=name.endswith(('-5001','-157')) or name=='strong-160'
            assert (p.returncode,t[0])==((1,'F') if failed else (0,'S')), (name,t)
            assert t[3]==0
            if name.startswith('weak-'):assert ev==['2'],name
            if name.startswith('follow-'):assert ev==['2']*(1 if name.startswith('follow-0-') else 2),name
            if name=='phase-sweep':assert ev==['2']*512 and t[7]==512
            if name=='strong-after-weak':assert ev==['2','1']
            if name=='four-slots':assert ev==['1']*4
            if name=='noisy-42':assert ev==['2']*128,(len(ev),ev[:8])
            if name.endswith(('-92','-93')):assert ev==['3']
            if name.endswith(('-156','-157')):assert ev==['0'] and rows[0][-1]&8192
            if name.endswith('-5001'):assert (t[1]&3)==3
    print('All',len(list(cases())),'cases matched across all three programs')
if __name__=='__main__':main()
