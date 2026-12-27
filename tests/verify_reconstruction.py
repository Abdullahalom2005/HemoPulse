"""Synthetic group scores and raw-input binary64 comparison. Run from repo root."""
import csv
import math
import subprocess
import random
from pathlib import Path
from tempfile import TemporaryDirectory
from overlap_challenge import ROOT,PAIR,GAP,CASES,M_SHAPES,generate,decode
from sync_challenge import stream
from advanced_reference import oracle

SEEDS=(71221,75709,83177,93139,99877)

def replay(data,path,expected_exit=0):
    path.write_bytes(data)
    proc=subprocess.run([ROOT/'build/reconstruct.exe',path],capture_output=True,check=False,timeout=45)
    assert proc.returncode==expected_exit,(proc.returncode,expected_exit,proc.stderr[-200:])
    frames=decode(proc.stdout)
    if expected_exit:
        assert not any(r[0] in ('S','P','H') for r in frames)
        assert sum(r[0]=='F' for r in frames)==1
    events=[r for r in frames if r[0]=='E']
    diagnostics=[list(map(int,r.split(b','))) for r in proc.stderr.splitlines()]
    trailer=next(r for r in frames if r[0] in ('S','F'))
    for e,d in zip(events,diagnostics,strict=True):
        assert e[1]==d[1] and 0<=d[3]<=100 and d[5]==int(d[3]>=60)
        if not d[5]:assert e[2] in (0,4) and e[3]==0
    if trailer[0]=='S':
        for k,classes in enumerate(((1,),(2,5))):
            assert sum(e[2] in classes for e in events)==trailer[6+k]
            sized=sum(e[2] in classes and e[3]!=50 for e in events)
            assert sum(r[3] for r in frames if r[:2]==['H',k])==sized
    return events,diagnostics,trailer


def atypical(case):
    # Widths outside the template grid, single peaks with a fourth-power profile.
    data=bytearray()
    truth=[]
    for i in range(60):
        k=1 if i%2 else 2
        h=90 if k==1 else 9
        width=17+2*(i%8)
        truth.append(([k],[h]))
        for j in range(GAP):
            t=2*(j-60)/width-1
            amp=h*16*math.exp(-6*t**4) if abs(t)<1 else 0
            data.extend(PAIR.pack(round(512+amp),round(512+amp*(.65 if k==1 else 1.15))))
    return data,truth


def mismatch(case,seed,count=60):
    """Continuously varying widths, tails and amplitudes outside the fit grid."""
    rng=random.Random(seed)
    data=bytearray()
    truth=[]
    for _ in range(count):
        w=rng.uniform(17,31)
        h=rng.uniform(68,102)
        small=rng.uniform(3,12)
        gap=round(.2*w)
        power=rng.uniform(1.75,2.55)
        scale=rng.uniform(.8,1.15)
        pair=case in ('variant_hidden','variant_holdout')
        red,platelet=.65,1.15
        if case.startswith('variant_holdout'):
            red,platelet=rng.uniform(.56,.74),rng.uniform(1.04,1.26)
            gap=round(w*rng.uniform(.15,.31))
            scale=rng.uniform(.72,1.3)
            power=rng.uniform(1.55,2.85)
        truth.append(([1,2],[h,small]) if pair else ([1],[h]))
        for j in range(GAP):
            u=(j-60)/w-.5
            a=16*h*math.exp(-abs(6*u)**power/2)
            b=16*small*math.exp(-.5*(6*(u-gap/w)/scale)**2) if pair else 0
            data.extend(PAIR.pack(round(512+a+b+rng.gauss(0,3)),
                                  round(512+red*a+platelet*b+rng.gauss(0,3))))
    return data,truth


def group_test(path):
    results=[]
    for case in (*CASES,'unseen_single','variant_single','variant_hidden',
                 'variant_holdout','variant_holdout_single'):
        total=exact=accurate=extra=rejected=outside=fits=residuals=0
        seeds=(117191,119291,121391,123491,125591) if case.startswith('variant_holdout') else SEEDS
        for seed in (seeds if case!='unseen_single' else [0]):
            if case.startswith('variant'):data,truth=mismatch(case,seed)
            else:data,truth=generate(case,seed) if seed else atypical(case)
            events,diag,trailer=replay(data,path)
            assert trailer[0]=='S'
            groups=[[] for _ in truth]
            rejected+=sum(not d[5] for d in diag)
            fits+=sum(d[2]==2 for d in diag)//2
            residuals+=sum(d[2]==3 for d in diag)//2
            for e in events:
                idx,t=divmod(e[1],GAP)
                if 55<=t<145:groups[idx].append(e)
                else:outside+=1
            for group,(labels,volumes) in zip(groups,truth):
                total+=1
                extra+=len(group)>len(labels)
                if [e[2] for e in group]==([4] if case in M_SHAPES else labels):
                    exact+=1
                    accurate+=all(abs(e[4]/65536-v)<=.15*v for e,v in zip(group,volumes))
        results.append([case,total,exact,accurate if case not in M_SHAPES and case!='blank' else '',
                        extra,rejected,outside,fits,residuals])
        print(*results[-1],flush=True)
    with (ROOT/'build/reconstruction.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('case groups exact within_15pct oversegmented rejected_events outside template_pairs residual_pairs'.split())
        w.writerows(results)
    for case,total,exact,accurate,extra,*rest in results:
        if case in ('close','hidden'):assert exact>=.7*total
        if case=='variant_hidden':assert exact>=.9*total and accurate>=.7*total
        if case in (*M_SHAPES,'single','unseen_single','variant_single'):assert not extra


def quality_tests(path):
    checks=[]
    for z,s,n,tail,mask in [(800,540,14,60,2),(700,650,100,60,4),(700,650,9,0,4),(4095,650,10,60,8)]:
        data=PAIR.pack(512,512)*100+PAIR.pack(z,s)*n+PAIR.pack(512,512)*tail
        events,diag,trailer=replay(data,path,expected_exit=int(tail==0))
        assert diag and all(d[4]&mask and not d[5] for d in diag)
        if tail==0:
            assert trailer[0]=='F' and trailer[1]&16384,trailer
        else:
            assert trailer[0]=='F' if mask==8 else trailer[0]=='S' and trailer[6:8]==[0,0]
        checks.append([z,s,n,tail,diag[0][3],diag[0][4],diag[0][5],trailer[0]])
    # A weak plateau crosses the trigger but has poor signal-to-noise.
    # Exercise the SQI independently of template selection and the classifier.
    noisy=b''.join(PAIR.pack(512+v,512-v) for v in [-7,7]*140)
    for height,passed in ((16,0),(90,1)):
        data=noisy+PAIR.pack(512+height,512+height)*14+PAIR.pack(512,512)*60
        events,diag,trailer=replay(data,path)
        assert len(events)==1 and diag[0][5]==passed and trailer[7]==passed
        if not passed:assert diag[0][4]&1 and events[0][2]==0
        checks.append([512+height,512+height,14,60,diag[0][3],diag[0][4],passed,trailer[0]])
    with (ROOT/'build/quality_checks.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('z s length quiet_tail score reasons passed trailer'.split())
        w.writerows(checks)


def reference_tests(path):
    report=[]
    for case in (*CASES,'unseen_single','variant_single','variant_hidden','fixed','drifting','shared'):
        if case.startswith('variant'):data=mismatch(case,7331,6)[0]
        elif case in ('fixed','drifting','shared'):data=stream(case,7331)[0][:4*360*12]
        else:data=generate(case,7331,6)[0] if case!='unseen_single' else atypical(case)[0][:GAP*4*6]
        events,diag,_=replay(data,path)
        observed={e[1]:(e[2],d[2],d[3],*[x/65536 for x in e[4:]]) for e,d in zip(events,diag)}
        floated=list(oracle(data))
        expected={t:tuple(r) for t,*r in floated}
        assert len(floated)==len(expected)
        assert len(events)==len(observed)
        keys=observed.keys() & expected.keys()
        same=[t for t in keys if observed[t][1]==expected[t][1]]
        disagreement=sum(observed[t][:3]!=expected[t][:3] for t in keys)
        errors=[round(max((abs(observed[t][j]-expected[t][j]) for t in same),default=0),6)
                for j in range(3,8)]
        report.append([case,len(observed),len(expected),len(keys),len(same),disagreement,*errors])
        print('float',*report[-1],flush=True)
    with (ROOT/'build/float_check.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('case fixed float matched_time same_method disagreements max_h max_s max_area max_width max_rise'.split())
        w.writerows(report)
    assert all(r[1]==r[2]==r[3]==r[4] and r[5]==0 for r in report)
    # Regression limits on this fixed suite, not clinical thresholds.
    for row in report:
        assert all(delta<=limit for delta,limit in zip(row[6:],(.2,.25,.4,1,.01))),row


if __name__=='__main__':
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'stream.bin'
        quality_tests(path)
        group_test(path)
        reference_tests(path)
