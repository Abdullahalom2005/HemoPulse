"""Compare whole wire streams and exit codes for both optimized configurations."""
import csv
import subprocess
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tempfile import TemporaryDirectory
import common_steps
import dsp_challenge as dsp
import overlap_challenge as overlap
import recovery_noise
import review_asymmetric
import sync_challenge as sync

def streams():
    for seed in (17,401,1057):
        for case in dsp.CASES:
            yield case,dsp.synth(case,seed)[0]
        for case in overlap.CASES:
            yield case,overlap.generate(case,seed)[0]
        for case in sync.CASES:
            yield case,sync.stream(case,seed)[0]
    for offset in (12,60,70,100,200):
        for mid in (False,True):
            yield 'common',common_steps.stream(offset,mid)
    for ch in (1,2):
        for delta in (12,20,40):
            yield 'asymmetric',review_asymmetric.stream(ch,delta,70)
        for noise in (6,7,8):
            yield 'recovery',recovery_noise.fixture(ch,noise,63,915)[0]
    yield 'rails',dsp.PAIR.pack(512,4095)*500
    yield 'bad',dsp.PAIR.pack(65535,0)*500
    yield 'negative_drift',dsp.PAIR.pack(418,412)*3000
    yield 'stuck',dsp.PAIR.pack(512,512)*6000
    for lag in (0,2,5,10):
        yield 'lag'+str(lag),sync.stream('fixed',2027)[0]

build=dsp.ROOT/'build'
with TemporaryDirectory(dir=build) as tmp, (build/'fast_parity.csv').open('w',newline='') as f:
    path=Path(tmp)/'adc.bin'
    ref=Path(tmp)/'gain.ref'
    report=csv.writer(f)
    report.writerow('reference candidate streams events'.split())
    totals={'adaptive':0,'full':0}
    for i,(case,data) in enumerate(streams(),1):
        path.write_bytes(data)
        adc=[640,961,1280,1919][i%4]
        ref.write_text('80 '+(' '.join([str(adc)]*5)))
        for old,new in [('adaptive','fast'),('full','full_fast')]:
            args=[path] if i%5==0 else [path,ref]
            if case.startswith('lag'):args=[path,ref,case[3:]]
            a,b=[subprocess.run([build/f'opt_replay_{m}.exe',*args],capture_output=True,timeout=15)
                 for m in (old,new)]
            assert (a.stdout,a.stderr,a.returncode)==(b.stdout,b.stderr,b.returncode),(i,case,old)
            totals[old]+=sum(r[0]=='E' for r in dsp.decode(b.stdout))
    for old,new in [('adaptive','fast'),('full','full_fast')]:
        report.writerow([old,new,i,totals[old]])
        print(old,new,i,totals[old])
