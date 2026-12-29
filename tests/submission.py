"""Release acceptance and stress characterization on the same input bytes."""
import csv
import os
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
from collections import Counter
from dsp_challenge import ROOT, PAIR, decode
from generate import generate
from common_steps import stream as step
from overlap_challenge import generate as groups, GAP
from verify_reconstruction import atypical
from sync_challenge import stream
from dashboard import replay as display
from advanced_reference import windows, rebound
from statistics import median

BUILD = ROOT/'build'
ADC = Path('build/input.bin')
QUIET = PAIR.pack(512,512)
HIGH = PAIR.pack(1952,1448)


def run(target):
    result = subprocess.run([BUILD/(target+'.exe'),ADC],capture_output=True,timeout=60)
    assert result.returncode in (0,1), (target,result.stderr)
    rows = decode(result.stdout,strict=target in ('replay','behavior','hemopulse'))
    trailer = next(r for r in rows if r[0] in ('F','S'))
    if trailer[0]=='F':
        assert not any(r[0] in ('S','P','H') for r in rows)
    else:
        assert not result.returncode and not trailer[3]
    return result.returncode,rows,trailer


def save(name,fields,data):
    with (BUILD/(name+'.csv')).open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow(fields.split())
        w.writerows(data)


def scan(data):
    """Offline 16-pair trigger experiment. Keep a block of context on both sides."""
    baseline=[512.,512.]
    keep=set()
    plateau=[]
    rebases=0
    for index in range(0,len(data),64):
        block=list(PAIR.iter_unpack(data[index:index+64]))
        offset=[median(x)-base for x,base in zip(zip(*block),baseline)]
        if any(max(x)-base>=8 or min(x)<=0 or max(x)>=4095
               for x,base in zip(zip(*block),baseline)):
            keep.update((index//64-1,index//64,index//64+1))
            plateau.append(offset)
            if len(plateau)>7:plateau.pop(0)
            if (len(plateau)==7 and min(offset)>=8 and abs(offset[0]-offset[1])<=10
                    and all(max(v)-min(v)<=10 for v in zip(*plateau))):
                baseline=[b+median(v) for b,v in zip(baseline,zip(*plateau))]
                plateau.clear()
                rebases+=1
        else:
            plateau.clear()
            baseline=[b+max(-16,min(16,x))/8 for b,x in zip(baseline,offset)]
    return keep,rebases


def review():
    block=[]
    for name,(data,truth) in [(c,stream(c,27361)[:2]) for c in ('shared','severe','fixed','drifting')]:
        keep,rebases=scan(data)
        n=(len(data)+63)//64
        covered=sum(t//16 in keep for t,*_ in truth)
        block.append([name,n,len(keep.intersection(range(n))),len(truth),covered,rebases])
    for shift in (12,70,200):
        keep,rebases=scan(step(shift,False))
        covered=sum((i*500+50)//16 in keep for i in range(200))
        block.append([f'step_{shift}',6250,len(keep.intersection(range(6250))),200,covered,rebases])
        assert covered==200 and rebases==1
    save('blocks','case blocks selected starts retained rebases',block)
    gain_rows=[]
    for gain in (12,14,16,18,20):
        truth=generate('mixed',3,12677,gain)
        for calibrated in (False,True):
            args=[BUILD/'replay.exe',ADC]
            if calibrated:
                ref=Path('build/beads.txt')
                ref.write_text('80 '+' '.join(str(80*gain+x) for x in (-2,-1,0,1,2)))
                args.append(ref)
            payload=subprocess.check_output(args)
            for app in ('behavior','hemopulse'):
                assert subprocess.check_output([BUILD/(app+'.exe'),*args[1:]],timeout=40)==payload
            events=[r for r in decode(payload,strict=True) if r[0]=='E']
            assert len(events)==len(truth)
            hits=sum(y==e[2] and abs(t-e[1])<12 for (t,y,_),e in zip(truth,events))
            gain_rows.append([gain,int(calibrated),len(events),hits])
            if calibrated:assert hits==len(truth)
    save('gain','gain calibrated truth correct',gain_rows)
    errors=[]
    for case in ('normal','low','mixed'):
        generate(case,2,19419)
        observed=[r for r in run('replay')[1] if r[0]=='E']
        diff=[]
        for e,(start,buf,_,_,incomplete) in zip(observed,windows(ADC.read_bytes()),strict=True):
            assert not incomplete and start==e[1]
            z,s,y=zip(*buf)
            floating=(max(z)/16,max(s)/16,sum(z)/80,len(z)/5,rebound(y)/16)
            diff.append([abs(v/65536-f) for v,f in zip(e[4:9],floating,strict=True)])
        worst=[max(x) for x in zip(*diff)]
        errors.append([case,len(diff),*worst])
        assert all(x<.01 for x in worst),(case,worst)
    save('fixed_error','case windows height scatter area width rebound',errors)


def check():
    report=[]
    scores=Counter()
    correct=Counter()

    def compare(name,data=None,mask=0,fatal=False):
        if data is not None:
            ADC.write_bytes(data)
        ref=run('replay')
        for target in ('behavior','hemopulse'):
            actual=run(target)
            assert actual==ref,(name,target,actual[2],ref[2])
        rc,rows,s=ref
        assert s[0]==('F' if fatal else 'S') and s[1]&mask==mask,(name,s)
        if fatal:
            assert rc==1,(name,rc)
        events=[r for r in rows if r[0]=='E']
        assert all(0<=r[3]<=100 for r in events)
        report.append([name,len(events),*s[:4],rc])
        return events

    flags={'micro':64,'macro':128,'wide':256,'clog':16,'compound':48,'drift':4}
    matrix=[]
    for case in 'normal mixed low micro macro wide clog compound drift steady burst'.split():
        for noise in ([2] if case in ('steady','burst') else [1,3,5]):
            truth=generate(case,noise,4991+noise,16)
            events=compare(case+'_'+str(noise),mask=flags.get(case,0))
            assert len(events)==len(truth),(case,noise,len(events))
            hits=baseline=0
            for row,(t,label,_) in zip(events,truth):
                assert abs(row[1]-t)<=12,(case,t,row)
                hits+=row[2]==label
                baseline+=(2 if row[4]<30*65536 else 1)==label
                scores[row[3]]+=1
                correct[row[3]]+=row[2]==label
            matrix.append([case,noise,len(truth),hits,baseline])
            assert hits==len(truth),(case,noise,hits)
    for delta in (12,70,100,200):
        for mid in (False,True):
            events=compare(f'step_{delta}_{int(mid)}',step(delta,mid),1024 if mid else 0)
            assert len(events)==200 and sum(e[2]==1 for e in events)==200-mid
    for length in (40,80,95):
        events=compare(f'flat_{length}',QUIET*128+PAIR.pack(712,712)*length+QUIET*64+HIGH*20+QUIET*80)
        assert len(events)==2 and events[-1][2]==1
    # Sweep every offset in both a 16-pair scan and a 256-pair DMA half.
    rng=random.Random(72911)
    for height in (32,1440):
        data=bytearray()
        truth=[]
        for offset in range(256):
            start=len(data)//4+256+offset
            truth.append(start)
            for t in range(768):
                pulse=256+offset<=t<276+offset
                drift=(len(data)//4)//8192
                data.extend(PAIR.pack(512+drift+height*pulse+rng.randint(-2,2),
                                      512+drift+(37 if height==32 else 936)*pulse+rng.randint(-2,2)))
        events=compare('boundary_'+str(height),data)
        assert len(events)==256 and all(abs(e[1]-t)<5 and e[2]==(2 if height==32 else 1)
                                        for e,t in zip(events,truth))
    for mode in ('fixed','drifting','shared','severe','shared_blank','severe_blank'):
        events=compare(mode,stream(mode,1057)[0])
        if mode.endswith('blank'):
            assert not any(e[2] in (1,2,5) for e in events)
    compare('empty',b'',16384,True)
    compare('exact_eof',QUIET*256)
    compare('invalid_after_event',QUIET*64+HIGH*20+QUIET*64+PAIR.pack(512,5000),16384,True)
    for n in (9,100,180):
        compare('eof_'+str(n),QUIET*110+HIGH*n,16384,True)
    for length in (1,2,3):
        compare('short_'+str(length),QUIET*256+b'x'*length,16384,True)
    compare('invalid_adc',QUIET*60+PAIR.pack(4096,512),16384,True)
    four=compare('four_slots',(QUIET*20+HIGH*20)*4+QUIET*80)
    assert len(four)==4 and all(e[2]==1 for e in four)
    compare('slots',(QUIET*10+HIGH*15)*7+QUIET*80,4096,True)
    compare('saturation',QUIET*160+PAIR.pack(512,4095)+QUIET*80,2,True)
    # Temporary obstruction with lower flow and wider pulses, then normal flow.
    compare('bubble_proxy',(HIGH*20+QUIET*480)*80+(HIGH*40+QUIET*1460)*8+
            (HIGH*20+QUIET*480)*80,16)
    overlap=[]
    for case in ('mixed','triple','rbc_pair','plt_pair','off_axis','deep_m','unequal_m',
                 'single','blank','hidden','unseen_single'):
        for seed in ([0] if case=='unseen_single' else [81733,91381,94253]):
            data,truth=groups(case,seed) if seed else atypical(case)
            events=compare(f'{case}_{seed}',data)
            before=run('integrated_fast')[1]
            def score(rows):
                buckets=[[] for _ in truth]
                outside=0
                for e in rows:
                    if e[0]!='E':continue
                    i,t=divmod(e[1],GAP)
                    if 55<=t<145:buckets[i].append(e[2])
                    else:outside+=1
                expected=[[4] if case in ('off_axis','deep_m','unequal_m') else y for y,_ in truth]
                return sum(a==b for a,b in zip(buckets,expected)),outside
            old,_=score(before)
            new,extra=score(events)
            if case=='blank':
                # Retain all diagnostic triggers, including those outside a truth window.
                assert not any(e[2] in (1,2,3,5) for e in events)
            if case in ('mixed','triple','off_axis','deep_m','unequal_m','single'):
                assert new>=old and not extra,(case,seed,new,old,extra)
            overlap.append([case,seed,len(truth),old,new,extra])
    for case in ('compound','fault','mixed'):
        rows,msg=display(case,'hemopulse')
        assert ('Counts withheld' in msg)==(case=='fault')
        if case=='compound':assert 'Clog' in msg and 'Dilution' in msg
    frames=Path('build/hemopulse.uart').read_bytes().splitlines(keepends=True)
    pos=next(i for i,f in enumerate(frames) if b',S,' in f)
    for invalid in (b''.join(frames[:-1]),b''.join(frames[:pos+1]),b''.join(frames[1:]),b'X'+b''.join(frames)):
        try:decode(invalid,strict=True)
        except ValueError:pass
        else:raise AssertionError('Corrupt UART accepted')
    save('acceptance','case events status flags depth lost exit',report)
    save('accuracy','case noise truth dual_correct height_correct',matrix)
    save('confidence','score correct events',[(k,correct[k],scores[k]) for k in sorted(scores)])
    save('separation','case seed groups previous release outside',overlap)
    print(len(report),'identical C, C++ and FreeRTOS replays, plus three dashboard scenarios')


if __name__=='__main__':
    if not __debug__:raise SystemExit('Enable assertions for validation')
    old=Path.cwd()
    with TemporaryDirectory(dir=BUILD) as tmp:
        try:
            os.chdir(tmp)
            Path('build').mkdir()
            review()
            check()
        finally:
            os.chdir(old)
