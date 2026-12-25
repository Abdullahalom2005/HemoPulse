"""Compare whole-event recovery before and after separation on the same ADC input."""
import csv
import math
import random
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from dsp_challenge import ROOT,PAIR,decode
from sync_challenge import pulse

CASES = ('rbc_pair','plt_pair','mixed','triple','severe','close','hidden',
         'off_axis','deep_m','unequal_m','single','blank')
M_SHAPES=('off_axis','deep_m','unequal_m')
SEEDS = (267,599,809,1139,1277)
VALIDATION = (2517,3271,4567,5977,8107)
GAP = 360

def generate(case,seed,count=60):
    rng=random.Random(seed)
    noise=random.Random(seed+9000)
    data=bytearray()
    truth=[]
    shared=0
    for i in range(count):
        shape=rng.randrange(3)
        width=rng.choice((20,24,28))
        sep=round(width*rng.uniform(.62,.86))
        kinds={'rbc_pair':[1,1], 'plt_pair':[2,2], 'mixed':[1,2],
               'triple':[1,1,1], 'severe':[1,2], 'close':[1,1],
               'hidden':[1,2], 'off_axis':[1], 'deep_m':[1],
               'unequal_m':[1], 'single':[rng.choice((1,2))], 'blank':[]}[case]
        if case in ('mixed','severe') and i%2:kinds.reverse()
        if case=='close':sep=round(width*.32)
        if case=='hidden':sep=round(width*.20)
        heights=[rng.uniform(68,101) if k==1 else rng.uniform(3,12) for k in kinds]
        ratios=[rng.uniform(.58,.72) if k==1 else rng.uniform(1.06,1.24) for k in kinds]
        truth.append((kinds,heights))
        asymmetry=rng.uniform(.65,.95) if case=='unequal_m' else 1
        for j in range(GAP):
            z=s=0
            for m,(h,r) in enumerate(zip(heights,ratios)):
                t=j-60-m*sep
                if case in M_SHAPES:
                    spacing=round(width*(.58 if case=='off_axis' else .79))
                    a=max(0,1-abs(t-width/2)/(width/2),
                          asymmetry*(1-abs(t-width/2-spacing)/(width/2)))
                else:
                    a=pulse(t,shape,width)
                z+=a*h*16
                s+=a*h*16*r
            shared=.8*shared+noise.gauss(0,1)
            c=3.2*shared+7*math.sin(j*math.tau/37) if case in ('severe','blank') else 0
            z+=512+c+noise.gauss(0,2)
            s+=512+.9*c+noise.gauss(0,2)
            data.extend(PAIR.pack(round(z),round(s)))
    return data,truth

def evaluate(path,case,seed,mode,truth):
    stream=subprocess.check_output([ROOT/'build'/(mode+'.exe'),path],timeout=15)
    rows=decode(stream)
    summary=next(r for r in rows if r[0] in ('S','F'))
    assert summary[0]=='S' and summary[3]==0,summary
    groups=[[] for _ in truth]
    outside=0
    for r in rows:
        if r[0]!='E':continue
        index,offset=divmod(r[1],GAP)
        if 55<=offset<145:groups[index].append(r)
        else:outside+=1
    exact=accurate=over=accepted=axis=0
    for events,(classes,volumes) in zip(groups,truth):
        accepted+=sum(e[2] in (1,2,5) for e in events)
        over+=len(events)>len(classes)
        axis+=any(e[2]==4 for e in events)
        if case in M_SHAPES:
            exact+=[e[2] for e in events]==[4]
        elif [e[2] for e in events]==classes:
            exact+=1
            accurate+=all(abs(e[4]/65536-v)<=.15*v for e,v in zip(events,volumes))
    return dict(case=case,seed=seed,mode=mode,groups=len(groups),exact=exact,
                within_15pct=accurate if case not in (*M_SHAPES,'blank') else '',
                oversegmented=over,accepted=accepted,axis=axis,outside=outside,
                peak=summary[2],lost=summary[3])

def main(validation=False):
    results=[]
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'stream.bin'
        for case in CASES:
            for seed in (VALIDATION if validation else SEEDS):
                data,truth=generate(case,seed)
                path.write_bytes(data)
                for mode in ('guard','overlap'):
                    results.append(evaluate(path,case,seed,mode,truth))
    name='overlap_validation.csv' if validation else 'overlap.csv'
    with (ROOT/'build'/name).open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)
    print('case, mode, exact, within_15pct, oversegmented, accepted, axis, outside')
    for case in CASES:
        for mode in ('guard','overlap'):
            group=[r for r in results if r['mode']==mode and r['case']==case]
            print(case,mode,*(sum(r[k] or 0 for r in group) for k in
                ('exact','within_15pct','oversegmented','accepted','axis','outside')))
    def total(case,mode,metric):
        return sum(r[metric] for r in results if r['mode']==mode and r['case']==case)
    for case in ('rbc_pair','plt_pair','mixed','triple','severe'):
        assert total(case,'overlap','exact')>total(case,'guard','exact')
    for case in (*M_SHAPES,'single','blank'):
        assert total(case,'overlap','oversegmented')==total(case,'guard','oversegmented')
        assert total(case,'overlap','accepted')==total(case,'guard','accepted')

if __name__=='__main__':
    main('--validation' in sys.argv)
