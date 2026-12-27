"""Run from HemoPulse adebaa2 root with python -B path/to/dma_stall_bounds.py.
Host-only, no scheduler. Drain every D or U completed DMA halves and at EOF.
The interval includes the normal half. Tasks drain instantaneously in this model.
"""
from pathlib import Path
import subprocess as sp
import runpy, tempfile, re, csv, hashlib

def check(ok, info):
    if not ok:
        raise RuntimeError(info)

def main(tmp):
    j = runpy.run_path('tests/dma3j.py')
    probe = runpy.run_path('tests/dma3x.py')['PROBE']
    src = tmp/'probe.c'
    src.write_text(probe)
    fw = Path('firmware')
    units = 'adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'
    modules = [fw/(x+'.c') for x in units.split()]
    exe = tmp/'probe.exe'
    sp.run(['gcc','-std=c11','-O2','-Ifirmware','-DDSP_EXPERIMENT','-DAUTO_SYNC',
            '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3','-DHP_ADAPTIVE_INDEPENDENT',
            '-DDSP_FAST',src,*modules,'-o',exe],check=True)
    print('Source digest',hashlib.sha256(b''.join(p.read_bytes().replace(b'\r\n',b'\n')
        for p in sorted([*fw.glob('*.h'),*fw.glob('*.inc'),fw/'main.c',*modules,
                         Path('tests/dma3x.py'),Path('tests/dma3j.py')], key=lambda p: p.as_posix()))).hexdigest())
    path = tmp/'data.bin'
    results = []
    def run(label,d,u,mode,base=None):
        p = sp.run([exe,path,str(d),str(u),'0','0'],capture_output=True,timeout=60)
        m = re.search(rb'ADAPT skip=(\d+) cap=(\d+) tx=(\d+) total=(\d+) peak=(\d+)',p.stderr)
        check(m,(label,d,u,p.returncode,p.stderr[-300:]))
        skip,cap,tx,total,peak = map(int,m.groups())
        rows = j['frames'](p)
        events = [v for k,v in rows if k=='E']
        trailers = [(k,v) for k,v in rows if k in ('F','S')]
        check(len(trailers)==1 and len(events)==total-tx,(label,d,u,trailers))
        k,v = trailers[0]
        flags = v[0]
        info = (label,d,u,mode,skip,cap,tx,total,peak,k,flags,p.returncode)
        print(*info)
        check(v[1]==peak and v[2]==cap+tx,info)
        if mode=='ok':
            check(not (skip or cap or tx or flags or p.returncode) and k=='S',info)
            if base is not None:
                check(j['normalized'](rows)==j['normalized'](base),info)
        else:
            check(k=='F' and p.returncode==1 and rows[-1][0]=='F' and
                  all(a=='E' for a,b in rows[:-1]),info)
            check(bool(flags&4096)==bool(skip) and bool(flags&512)==bool(cap or tx),info)
            if mode=='wave':
                check(skip>0 and cap==tx==0,info)
            elif mode=='tx':
                original=[a for name,a in base if name=='E']
                check(tx>0 and skip==cap==0 and total==len(original),info)
                it=iter(original)
                check(events[:128]==original[:128] and all(e in it for e in events),info)
            elif mode=='cap':
                check((skip,cap,tx,total,peak)==(125,22,0,128,128),info)
        results.append([*info,len(events)])
        return rows
    print('fixture DSP UART expected skip cap tx classified capPeak trailer flags exit')
    for label,n,gap,pair,d,u in [('steady',10000,500,False,5,250),
                                  ('burst',2000,250,False,2,125),
                                  ('doublet',2000,250,True,2,62)]:
        path.write_bytes(j['stream'](n,gap,30,pair)[:4*n*gap])
        base=run(label,1,1,'ok')
        check(sum(k=='E' for k,v in base)==n*(1+int(pair)),label)
        run(label,d,1,'ok',base)
        run(label,d+1,1,'wave',base)
        run(label,1,u,'ok',base)
        run(label,1,u+1,'tx',base)
        if label=='burst':
            run(label,d,124,'ok',base)
            check(run(label,d,125,'tx',base)[-1][1][2]==7,'review 2/125 loss count')
        else:
            run(label,d,u,'ok',base)
    # Vary the phase of a 100 ms input relative to half boundaries.
    # Check both a single-output and a split-output stream.
    for offset in (0,1,17,64,125,180,210):
        for pair,u in [(False,124),(True,62)]:
            label=('split' if pair else 'single')+'-offset-'+str(offset)
            path.write_bytes(j['stream'](2000,250,offset,pair)[:4*500000])
            base=run(label,1,1,'ok')
            check(sum(k=='E' for k,v in base)==2000*(1+int(pair)),label)
            run(label,2,u,'ok',base)
    path.write_bytes(j['stream'](150,250,30,False)[:4*37500])
    run('capture-full',1000,1,'cap')
    return results

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='hp_bounds_') as t:
        results=main(Path(t).resolve())
    Path('build').mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir='build',prefix='stall_bounds_',suffix='.csv',
                                     newline='',delete=False) as f:
        w=csv.writer(f)
        w.writerow('fixture dsp_halves uart_halves expected skip capture_loss tx_loss classified capture_peak trailer flags exit emitted'.split())
        w.writerows(results)
    print(len(results),'checks passed including expected failures. Deterministic host only.')
    print('CSV',f.name)
