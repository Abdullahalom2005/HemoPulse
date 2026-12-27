"""Run in a separate project copy. Native GCC, NumPy and profiler dependencies."""
import support as r
from support import require,sp,FW,HERE
import numpy as np
from collections import Counter
def streams():
    yield from r.fixtures()
    yield from r.additional()
    for name,data,_ in r.directed():yield name,data
    for w in (95,96,100,112,128,160,200,320):
        for offset in range(16):
            yield f'rect{w}-{offset}',r.Q*(400+offset)+r.HIGH*w+r.Q*512
    for ch in (0,1):
        for delta in range(3,9):
            for pos in range(16):
                row=[512,512]
                row[ch]+=delta
                lane=r.PAIR.pack(*row)
                yield f'release{ch}-{delta}-{pos}',r.Q*256+r.HIGH*96+lane*pos+r.Q+lane*(15-pos)+r.Q*256
    yield 'down100',r.Q*512+r.PAIR.pack(412,412)*2048
    for seed in range(83100,83108):
        rng=np.random.default_rng(seed)
        # Random gaps with a 32-pair floor and an exact total of 100000 pairs.
        starts=8+32*np.arange(400)+np.sort(rng.integers(0,100000-32*400,400))
        pulse=np.zeros((100000,2))
        for i in starts:
            pulse[i:i+20]=np.rint(np.maximum(0,10-abs(np.arange(20)-10))[:,None]*[4.8,5.52])
        for n in (1,8,16,17,18,20,'g6','g8','g10','z30','s30','z200','s200'):
            if isinstance(n,int): noise=rng.integers(-n,n+1,pulse.shape)
            elif n[0]=='g':noise=np.rint(rng.normal(0,int(n[1:]),pulse.shape))
            else:
                amp=int(n[1:])
                noise=np.zeros_like(pulse)
                noise[:,int(n[0]=='s')]=rng.integers(-amp,amp+1,len(pulse))
            yield f'random-{n}-{seed}',(512+noise+pulse).astype('<u2').tobytes()
        for amp in (0,8,12,16):
            a=np.frombuffer(r.stream(400,250,125,False)[:400000],dtype='<u2').reshape(-1,2)
            yield f'step-{amp}-{seed}',(a+rng.integers(-amp,amp+1,a.shape)+40*(np.arange(len(a))[:,None]>=50000)).astype('<u2').tobytes()
def check(d):
    text=(HERE/'detector.c').read_text()
    marker='prevs=x[n-1].s*Q-bs; tick+=n;'
    require(text.count(marker)==1,'skip instrumentation mismatch')
    (d/'count.c').write_text('unsigned skips;\n'+text.replace(marker,marker+' ++skips;'))
    (d/'probe.c').write_text('extern unsigned skips;\n'+(HERE/'replay.c').read_text().replace('    return finish_run();','    fprintf(stderr, "%u", skips); return finish_run();'))
    for mode in ['v4','skip','slow']:
        src=HERE/'detector_v4.c' if mode=='v4' else d/'count.c'
        flags=['-DDISABLE_SKIP'] if mode=='slow' else []
        sp.run(['gcc','-O2','-std=c11','-I'+str(FW),'-I'+str(HERE),*flags,src,(HERE/'replay.c' if mode=='v4' else d/'probe.c'),
            *[FW/(f+'.c') for f in ('ring_buffer','anomaly','dsp','statistics','calibration','classifier','uart')],
            '-o',d/(mode+'.exe')],cwd=d,check=True)
    skips=[]
    def execute(mode):
        q=sp.run([d/(mode+'.exe'),'input','trace'],cwd=d,capture_output=True,timeout=20)
        require(q.returncode in (0,1),(mode,q.stderr))
        if mode=="skip":skips.append(int(q.stderr))
        if mode=="slow":require(int(q.stderr)==0,mode)
        return q.returncode,q.stdout,(d/'trace').read_bytes()
    outcomes=Counter()
    failed=[]
    for count,(name,data) in enumerate(streams(),1):
        (d/'input').write_bytes(data)
        fast=execute('skip')
        require(fast==execute('slow'),name)
        if name.startswith('random') or name=='down100':
            label=name.split('-')[1] if '-' in name else name
            for mode,result in [('v4',execute('v4')),('v5',fast)]:
                rows=r.decode(result[1])
                t=next(x for x in rows if x[0] in ('S','F'))
                outcomes[label,mode,t[0]]+=1
                print(name,mode,*t[:2],sum(x[0]=='E' for x in rows))
                if mode=='v5' and label in ('1','8') and t[0]!='S':failed.append(name)
    print('Identical UART, exit and half traces',count)
    print("skipped blocks",sum(skips),"streams",sum(x>0 for x in skips))
    require(sum(skips)>0,"unexercised")
    print(outcomes)
    require(not failed,failed)
if __name__=='__main__':
    with r.TemporaryDirectory() as tmp:check(r.Path(tmp))
