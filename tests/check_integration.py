"""Compare 256-pair service to immediate processing on the same ADC bytes."""
import csv
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT, PAIR, decode
from generate import generate
from overlap_challenge import generate as overlaps
from sync_challenge import stream
from common_steps import stream as step
from recovery_noise import fixture

def replay(mode,path):
    proc=subprocess.run([ROOT/'build'/(mode+'.exe'),path],capture_output=True,timeout=45)
    rows=decode(proc.stdout)
    trailer=next(r for r in rows if r[0] in ('F','S'))
    if trailer[0]=='F':
        assert not any(r[0] in ('S','P','H') for r in rows)
    else:
        assert proc.returncode==0 and trailer[3]==0
        events=[r for r in rows if r[0]=='E']
        assert trailer[4]==len(events)
        for channel,kinds in enumerate(((1,),(2,5))):
            accepted=[e for e in events if e[2] in kinds]
            assert len(accepted)==trailer[6+channel]
            assert sum(e[3]!=50 for e in accepted)==sum(h[3] for h in rows if h[:2]==['H',channel])
    return rows,trailer,proc.returncode

def normalized(rows):
    # Queue depth depends on the interval between drains.
    return [r[:2]+r[3:] if r[0] in ('S','F') else r for r in rows]

def cases(path):
    for case in ('steady','burst','mixed','compound','fault'):
        truth=generate(case,2,441,16)
        yield case,truth,2 if case=='fault' else 0
    for case in ('mixed','triple','rbc_pair','plt_pair','off_axis'):
        path.write_bytes(overlaps(case,71221)[0])
        yield 'overlap_'+case,None,0
    for case in ('fixed','drifting','shared','severe'):
        path.write_bytes(stream(case,1057)[0])
        yield case,None,0
    for delta in (70,100,200):
        path.write_bytes(step(delta,True))
        yield 'step_'+str(delta),None,32768 if delta==200 else 0
    path.write_bytes(fixture(1,8,63,915)[0])
    yield 'recovery',None,0
    quiet,high=PAIR.pack(512,512),PAIR.pack(1952,1448)
    path.write_bytes(quiet*245+high*20+quiet*80)
    yield 'cross_boundary',[(245,1,90)],0
    path.write_bytes(quiet*90+high*20+quiet*80+b'x')
    yield 'partial_pair',None,16384

def check():
    Path('build').mkdir()
    path=Path('build/input.bin')
    report=[]
    for case,truth,fatal in cases(path):
        ref,_,_=replay('overlap',path)
        rows,s,rc=replay('integrated',path)
        if case in ('fault','step_200'):
            # Research replay alone can retain the unfinished diagnostic.
            assert ref[-1][0]==s[0]=='F' and s[1]&16384 and rc==1
            if len(ref)==len(rows)+1:
                assert ref[-2][0]=='E' and ref[-2][2:4]==[0,0]
                ref.pop(-2)
            assert normalized(rows)==normalized(ref)
        else:
            assert normalized(rows)==normalized(ref),(case,rows[-1],ref[-1])
        assert (rows,s,rc)==replay('integrated_fast',path),case
        assert s[0]==('F' if fatal else 'S') and s[1]&fatal==fatal,case
        events=[r for r in rows if r[0]=='E']
        if truth and not fatal:
            assert len(events)==len(truth),case
            assert all(abs(e[1]-t)<=12 and e[2]==k for e,(t,k,_) in zip(events,truth)),case
        report.append([case,len(events),*s[:4]])
    for mode in ('integrated','integrated_fast'):
        quiet,high=PAIR.pack(512,512),PAIR.pack(1952,1448)
        for name,data,mask in [('missing_edge',quiet*120+high*12,16384),
                               ('slot_exhaustion',(quiet*20+high*20)*4+quiet*80,4096)]:
            path.write_bytes(data)
            rows,s,rc=replay(mode,path)
            assert rc and s[0]=='F' and s[1]&mask and not s[3],(name,mode,s)
            report.append([mode+'_'+name,sum(r[0]=='E' for r in rows),*s[:4]])
    return report

if __name__=='__main__':
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        old=Path.cwd()
        try:
            os.chdir(tmp)
            rows=check()
        finally:
            os.chdir(old)
    with (ROOT/'build/integration.csv').open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow('case events trailer flags peak_depth queue_losses'.split())
        writer.writerows(rows)
    print(len(rows),'integration checks passed')
