"""Member 1 common baseline-step regression at 5 MSPS."""
import random
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT, PAIR, decode

def stream(delta,mid):
    rng=random.Random(731)
    data=bytearray()
    for t in range(100000):
        high=50<=t%500<70
        base=512+(delta if t>= (50060 if mid else 49800) else 0)
        data.extend(PAIR.pack(base+1440*high+rng.randint(-1,1),
                              base+936*high+rng.randint(-1,1)))
    return data

def check():
    failures=[]
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'adc.bin'
        for delta in (12,60,70,100,200):
            for mid in (False,True):
                path.write_bytes(stream(delta,mid))
                for mode in ('adaptive','auto','guard','overlap'):
                    proc=subprocess.run([ROOT/'build'/(mode+'.exe'),path],capture_output=True)
                    rows=decode(proc.stdout)
                    trailer=next(r for r in rows if r[0] in ('F','S'))
                    ev=[r for r in rows if r[0]=='E']
                    if mode=='overlap':print(delta,mid,trailer[:7])
                    if delta==200:
                        ok=proc.returncode!=0 and trailer[0]=='F' and trailer[1]&32768 and not any(r[0] in 'SPH' for r in rows)
                    else:
                        ok=(trailer[0]=='S' and trailer[6]==200-mid and len(ev)==200
                            and all(abs(e[1]-i*500-50)<22 and e[2]==(0 if mid and i==100 else 1)
                                    for i,e in enumerate(ev)))
                    if not ok:failures.append((delta,mid,mode))
        for mode in ('adaptive','auto','guard','overlap'):
            for height in (70,100,1440):
                quiet=PAIR.pack(512,512)
                path.write_bytes(quiet*150+PAIR.pack(512+height,512+height)*80+
                                 quiet*200+PAIR.pack(1952,1448)*20+quiet*150)
                rows=decode(subprocess.check_output([ROOT/'build'/(mode+'.exe'),path]))
                assert [r[2] for r in rows if r[0]=='E']==[3,1],(height,mode,rows)
                assert next(r for r in rows if r[0] in ('S','F'))[0]=='S'
        for mode in ('auto','guard','overlap'):
            path.write_bytes(PAIR.pack(512,512)*32+b'x')
            proc=subprocess.run([ROOT/'build'/(mode+'.exe'),path],capture_output=True)
            assert proc.returncode and decode(proc.stdout)==[['F',16384,0,0]]
    assert not failures,failures
if __name__=='__main__':check()
