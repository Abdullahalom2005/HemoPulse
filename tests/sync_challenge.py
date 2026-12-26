"""Compare causal sync against the unchanged detector on identical streams."""
import csv
import math
import random
import sys
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
from dsp_challenge import ROOT, PAIR, decode, score

SEEDS = (105, 223, 407, 619, 811)
VALIDATION = (1729, 2039, 3061, 4441, 5179)
CASES = ('aligned','fixed','stepped','drifting','shared','shared_blank','severe','severe_blank')
N = 120

def delay(case,i):
    if case=='aligned': return 0
    if case=='fixed': return 10
    if case=='drifting': return round(5+5*math.sin(i*math.tau/60))
    return (0,10,3,8)[i//30]

def pulse(t,shape,width):
    # Compact Gaussian, split Gaussian with a long falling edge, and
    # a smooth raised cosine. All supports start at t=0.
    if t<0 or t>width: return 0
    u=t/width
    if shape==2: return .5-.5*math.cos(u*math.tau)
    peak=.32 if shape==1 else .5
    x=(u-peak)/(peak if u<peak else 1-peak)
    return (math.exp(-4.5*x*x)-math.exp(-4.5))/(1-math.exp(-4.5))

def stream(case,seed):
    rng=random.Random(seed)
    noise=random.Random(7000+seed)
    shared=random.Random(9000+seed)
    severe=case.startswith('severe')
    correlated=severe or case.startswith('shared')
    blank=case.endswith('blank')
    data,truth,anchors=bytearray(),[],[]
    common=0.
    for i in range(N):
        k=1 if i%4==0 else 2
        fl=rng.uniform(70,110) if k==1 else rng.uniform(2,6)
        width=rng.choice((14,18,24,30))
        shape=rng.randrange(3)
        gap=rng.randrange(250,490)
        lag=delay(case,i)
        start=len(data)//4+50
        if not blank:
            truth.append((start,k,fl))
            if k==1:anchors.append((start,lag))
        for j in range(gap):
            t=len(data)//4
            base=24*math.sin(t*math.tau/17000)
            common=.80*common+shared.gauss(0,1)
            hum=math.sin(t*math.tau/37)
            spike=shared.random()<.002
            c=0.
            if correlated:
                c=(3.2*common+7*hum if severe else 1.4*common+3*hum)
                if spike:c+=80
            amp=0 if blank else fl*16
            z=512+base+amp*pulse(j-50,shape,width)+noise.gauss(0,3)+c
            s=512-base/2+amp*(.65 if k==1 else 1.15)*pulse(j-50-lag,shape,width)+noise.gauss(0,3)+.9*c
            data.extend(PAIR.pack(round(z),round(s)))
    return data,truth,anchors

def replay(exe,path,truth,anchors,args=()):
    proc=subprocess.run([ROOT/'build'/(exe+'.exe'),path,*args],capture_output=True,timeout=15,check=True)
    rows=decode(proc.stdout)
    summary=next(r for r in rows if r[0] in ('S','F'))
    assert summary[0]=='S' and summary[3]==0,summary
    events=[r for r in rows if r[0]=='E']
    metrics=score(events,truth)
    metrics.update(peak=summary[2],lost=summary[3],flags=summary[1])
    if exe=='sync_log':
        updates=[tuple(map(int,line.split(b','))) for line in proc.stderr.splitlines()]
        errors=[abs(value-lag) for start,lag in anchors for t,value in updates if start<=t<=start+100]
        metrics.update(updates=len(updates),matched_anchors=len(errors),
                       lag_error_sum=sum(errors),exact=sum(e==0 for e in errors))
        if not truth:assert not updates
    return metrics,rows

def main(validation=False):
    rows=[]
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'data.bin'
        ref=Path(tmp)/'standard.ref'
        ref.write_text('80 1280 1280 1280 1280 1280')
        for case in CASES:
            seeds = VALIDATION if validation else SEEDS
            for seed in seeds:
                data,truth,anchors=stream(case,seed)
                path.write_bytes(data)
                for mode,exe in [('off','adaptive'),('auto','sync_log'),('guard','guard'),('known','adaptive')]:
                    if mode=='known' and case!='fixed':continue
                    args=[ref,'10'] if mode=='known' else []
                    result,frames=replay(exe,path,truth,anchors,args)
                    if mode=='auto':
                        if seed==seeds[0]:
                            assert frames==replay('auto',path,truth,anchors)[1]
                        if case in ('aligned','fixed'):
                            assert result['matched_anchors']==len(anchors)
                            assert result['lag_error_sum']==0
                    rows.append(dict(case=case,seed=seed,mode=mode,**result))
    name='sync_validation.csv' if validation else 'sync_challenge.csv'
    with (ROOT/'build'/name).open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)
    print('case mode correct_PLT missed extra_triggers extra_counts updates exact lag_error_sum')
    for key in dict.fromkeys((r['case'],r['mode']) for r in rows):
        group=[r for r in rows if (r['case'],r['mode'])==key]
        print(*key,*(sum(r.get(k,0) for r in group) for k in
                     ('correct_plt','missed','extra_triggers','extra_counts','updates','exact','lag_error_sum')))
    def total(case,mode,key):
        return sum(r[key] for r in rows if r['case']==case and r['mode']==mode)
    for case in ('fixed','stepped','drifting'):
        assert total(case,'auto','correct_plt')>total(case,'off','correct_plt')
    for case in ('severe','severe_blank'):
        assert total(case,'guard','extra_counts')<total(case,'auto','extra_counts')
    assert total('severe','guard','correct_plt')>=.9*total('severe','guard','true_plt')

if __name__=='__main__':
    main('--validation' in sys.argv)
