"""Regression streams derived from Member 1's report. Run after build_dsp.py."""
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT, PAIR, decode


def fixture(step=0, flat=False, lag=0, phase=0):
    data, truth = bytearray(), []
    rng = random.Random(197)
    for i in range(201):
        start = i*320+60
        truth.append(start)
        h = 1400 if i%3==0 else 96
        for j in range(320):
            base = 512 + (step if i*320+j>=32000+phase else 0)
            z = h*max(0,10-abs(j-70))//10
            s = 0 if flat else h*max(0,10-abs(j-70-lag))//12
            data.extend(PAIR.pack(base+z+rng.randint(-3,3),base+s+rng.randint(-3,3)))
    return data,truth


def check():
    failures=[]
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'stream.bin'
        for name,args in [('healthy',{}),('flat',dict(flat=True)),('delay',dict(lag=10)),
                          *[(str(step),dict(step=step)) for step in (12,20,40)],
                          *[('edge'+str(j),dict(step=20,phase=j)) for j in (30,60,70,80)]]:
            data,truth=fixture(**args)
            path.write_bytes(data)
            for mode in ('adaptive','auto','guard','overlap'):
                rows=decode(subprocess.check_output([ROOT/'build'/(mode+'.exe'),path]))
                trailer=next(r for r in rows if r[0] in ('F','S'))
                events=[r for r in rows if r[0]=='E']
                matched=sum(any(abs(e[1]-t)<=16 for e in events) for t in truth)
                print(name,mode,matched,len(events),*trailer[:2])
                good=trailer[0]=='S' and not trailer[1]&3
                if name=='flat':
                    good=trailer[0]=='F' and trailer[1]&3==2 and all(
                        e[2]==0 and e[4]>0 and e[5]==0 for e in events)
                elif name.startswith('edge'):
                    good=good and events[100][2]==0
                elif name!='delay':
                    good=good and all(e[2]==(1 if i%3==0 else 2) for i,e in enumerate(events))
                if not good or matched!=201 or len(events)!=201:
                    failures.append((name,mode))
    assert not failures,failures


if __name__=='__main__':
    check()
