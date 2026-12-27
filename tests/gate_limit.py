"""Distinguish a wide, released pulse from an acquisition stall."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from dsp_challenge import ROOT, PAIR, decode

quiet=PAIR.pack(512,512)
high=PAIR.pack(1952,1448)
normal=high*20+quiet*480
modes=('adaptive','auto','guard','overlap','reconstruct')

def check():
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'width.bin'
        for width,gap,tail in [(92,0,True),(93,0,True),(93,1000,True),
                               (100,1000,True),(156,0,True),(157,0,True),(180,0,True),
                              (100,0,False),(20,0,False)]:
            path.write_bytes(quiet*100+normal*70+quiet*gap+high*width+
                             (quiet*500+normal*3 if tail else b''))
            for mode in modes:
                proc=subprocess.run([ROOT/'build'/(mode+'.exe'),path],capture_output=True)
                rows=decode(proc.stdout)
                events=[r for r in rows if r[0]=='E']
                trailer=next(r for r in rows if r[0] in ('S','F'))
                if not tail:
                    assert proc.returncode!=0,(mode,width,proc.returncode)
                    assert trailer[0]=='F',(mode,width,trailer)
                    assert trailer[1]&(16384|32768),(mode,width,trailer)
                    assert not any(r[0] in ('S','P','H') for r in rows)
                    assert len(events) in (70,71),(mode,width,len(events))
                    continue
                event=events[70]
                if mode=='adaptive':print(width,gap,tail,event[2],event[7]/65536,trailer[:7])
                if width>=157 or not tail:
                    assert trailer[0]=='F' and trailer[1]&32768,(mode,width,trailer)
                    assert not any(r[0] in ('S','P','H') for r in rows)
                else:
                    assert trailer[0]=='S' and trailer[6]==73 and len(events)==74,(mode,width,trailer)
                    assert all(e[2]==1 for e in events[71:])
                    assert sum(r[3] for r in rows if r[:2]==['H',0])==73
                    assert bool(trailer[1]&16)==bool(gap),(mode,width,trailer)
                    if width==92:assert event[2]==3
                    else:assert event[2:4]==[0,0] and trailer[1]&8192 and not trailer[5]
if __name__=='__main__':check()
