"""Member 1 follow-up. Compare asymmetric step recovery and width semantics."""
import random
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT, PAIR, decode

def stream(channel, offset, phase):
    rng=random.Random(4401)
    data=bytearray()
    for i in range(201):
        for j in range(320):
            h=1440 if 60<=j<80 else 0
            step=offset if (i,j)>=(100,phase) else 0
            z=512+h+(step if channel==1 else 0)
            s=512+h*2//3+(step if channel==2 else 0)
            data.extend(PAIR.pack(z+rng.randint(-2,2),s+rng.randint(-2,2)))
    return data

def check():
    failures=[]
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'adc.bin'
        for ch,delta,phase in [(0,0,0)]+[(c,d,j) for c in (1,2) for d in (12,20,40) for j in (63,70,79)]:
            path.write_bytes(stream(ch,delta,phase))
            for mode in ('baseline','adaptive','auto','guard','overlap'):
                if ch and mode=='baseline':continue
                rows=decode(subprocess.check_output([ROOT/'build'/(mode+'.exe'),path]))
                events=[r for r in rows if r[0]=='E']
                summary=next(r for r in rows if r[0] in ('F','S'))
                if not ch:
                    samples=21 if mode=='baseline' else 23
                    assert all(e[7]==samples*65536//5 for e in events),mode
                if not ch or (delta,phase)==(20,70):
                    print(ch,delta,mode,summary[:7],round(events[0][7]/65536,2))
                sized=sum(r[3] for r in rows if r[:2]==['H',0])
                if not (summary[0]=='S' and summary[1]==(3072 if ch else 0) and summary[3]==0
                        and summary[6]==201 and sized==(200 if ch else 201)
                        and (not ch or events[100][3]==50)
                        and len(events)==201 and all(e[2]==1 and abs(e[1]-320*i-60)<=4
                                                     for i,e in enumerate(events))):
                    failures.append((ch,delta,phase,mode))
    assert not failures,(len(failures),failures[:4])

if __name__=='__main__':
    check()
