"""Check classifier boundaries, counts, indices, QC and cross-build labels."""
import csv
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT,decode,reference
from generate import generate
from uart_decoder import decode_frames

def replay(mode,*args,expect_fault=False):
    proc=subprocess.run([ROOT/'build'/(mode+'.exe'),*args],stdout=subprocess.PIPE,timeout=45)
    # The contract executable records events internally and emits only
    # summary frames. run() checks its entire output against exact values.
    rows=decode_frames(proc.stdout) if mode=='classifier_contract' else decode(proc.stdout)
    if expect_fault:
        assert proc.returncode in (0,1) and rows[-1][0]=='F' and rows[-1][1]&2
        assert not any(r[0] in ('S','P','H') for r in rows)
    else:
        proc.check_returncode()
    return rows

def run():
    summary,*rest=replay('classifier_contract')
    assert summary[:9]==['S',3072+32,0,0,5,1,3,1,5],summary
    assert summary[9]==90*65536 and abs(summary[10]/65536-100/9)<.001
    assert summary[11]==10*65536
    assert rest==[['P',1],['H',0,80,1],['H',0,100,1],['H',1,10,1]]
    assert replay('classifier_contract','delayed')==[['F',4096+8192,17,0]]
    Path('build').mkdir()
    path=Path('build/input.bin')
    results=[]
    for case in ('mixed','micro','macro','wide','clog','compound','drift','fault','burst'):
        for noise in ((1,3,5) if case=='mixed' else (2,)):
            truth=generate(case,noise,2207+noise,16)
            ref=list(reference(path.read_bytes()))
            for mode in ('host','model','rtos','adaptive','overlap'):
                rows=replay(mode,path,expect_fault=case=='fault')
                payload=[r[:2]+r[3:] if r[0] in ('F','S') else r for r in rows]
                if mode=='host':gold=payload
                if mode in ('model','rtos'):assert gold==payload,(case,mode)
                trailer=next(r for r in rows if r[0] in ('S','F'))
                if case=='fault':
                    assert trailer[0]=='F' and trailer[1]&2
                    continue
                assert trailer[0]=='S' and not trailer[3],trailer
                flags={'micro':64,'macro':128,'wide':256,'clog':16,'compound':48,'drift':4}
                mask=flags.get(case,0)
                assert trailer[1]&mask==mask,(case,mode,trailer)
                events=[r for r in rows if r[0]=='E']
                assert len(events)==len(truth)==len(ref),(case,mode,len(events))
                correct=baseline=diff=0
                for e,(t,k,_),flt in zip(events,truth,ref):
                    assert abs(e[1]-t)<=12
                    correct+=e[2]==k
                    baseline+=(2 if e[4]<30*65536 else 1)==k
                    diff+=e[2]!=flt[0]
                assert correct==len(truth),(case,mode,correct)
                for channel in (0,1):
                    assert sum(r[3] for r in rows if r[:2]==['H',channel])==trailer[6+channel]
                results.append([case,noise,mode,len(events),correct,baseline,diff,trailer[1]])
    return results

if __name__=='__main__':
    old=Path.cwd()
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        try:
            os.chdir(tmp)
            rows=run()
        finally:
            os.chdir(old)
    with (ROOT/'build/classifier_checks.csv').open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow('case noise build events correct height_only_correct float_label_differences flags'.split())
        writer.writerows(rows)
    print(len(rows),'valid runs plus five channel-fault suppressions')
