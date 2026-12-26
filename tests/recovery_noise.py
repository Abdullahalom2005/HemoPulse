"""Independent noisy step sweep. Delay is measured from the falling edge."""
import random
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT,PAIR,decode

def fixture(channel,noise,gap,seed,step=40):
    rng=random.Random(seed)
    starts=[128,448,468+gap,788+gap,1108+gap]
    buf=bytearray()
    for t in range(starts[-1]+160):
        pulse=any(start<=t<start+20 for start in starts)
        offset=step if t>=458 else 0
        z=512+1440*pulse+(offset if channel==1 else 0)
        s=512+960*pulse+(offset if channel==2 else 0)
        buf.extend(PAIR.pack(z+rng.randint(-noise,noise),s+rng.randint(-noise,noise)))
    return buf,starts

def check():
    failures=[]
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'stream.bin'
        for noise in (6,7,8):
            for gap in (63,128):
                passed=0
                for ch in (1,2):
                    for seed in range(901,909):
                        data,starts=fixture(ch,noise,gap,seed)
                        path.write_bytes(data)
                        for mode in ('adaptive','auto','guard','overlap'):
                            rows=decode(subprocess.check_output([ROOT/'build'/(mode+'.exe'),path]))
                            events=[r for r in rows if r[0]=='E']
                            trailer=next(r for r in rows if r[0] in ('S','F'))
                            sized=sum(r[3] for r in rows if r[:2]==['H',0])
                            if (trailer[0]=='S' and trailer[1]==3072 and trailer[3]==0 and trailer[6]==5
                                and sized==4 and events[1][3]==50
                                and len(events)==5 and all(e[2]==1 and abs(e[1]-t)<=4
                                    for e,t in zip(events,starts))):
                                passed+=1
                            else:failures.append((noise,gap,ch,seed,mode,trailer[:7]))
                print(noise,gap,passed,'/64',flush=True)
    assert not failures,(len(failures),failures[:3])

if __name__=='__main__':
    check()
