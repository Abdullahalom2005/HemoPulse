"""Run after build.py --adaptive-independent. No scheduler timing assertion.
Use deterministic interleavings on the host and fixed-cadence Win32 smoke cases.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import runpy, subprocess as sp, sys, re

PROBE=r'''
#include <assert.h>
#define main regular_main
#include "main.c"
#undef main
int main(int argc,char **argv){
 assert(argc==6 && load_source(argv[1]));
 unsigned force=atoi(argv[5]);
 if(force){
   unsigned k=(force-1)%2;
   if(k){source_step();assert(capture_step()==1);}
   source_step();
   DmaHalf *h=&halves[k];
   assert(h->state==DMA_READY && h->count==HALF);
   if(force>2)WRITE(h->state,DMA_READING);
   unsigned state=h->state;
   Sample before[HALF];
   memcpy(before,dma[k],sizeof before);
   source_step();
   assert(source_stopped && overrun_state==state && produced==k+2);
   assert(h->state==state && !memcmp(before,dma[k],sizeof before));
   return 0;
 }
 drive(atoi(argv[2]),atoi(argv[3]),atoi(argv[4]));
 return 5;
}
'''

def require(ok,detail):
    if not ok:
        raise RuntimeError(detail)

def main(tmp):
    api=runpy.run_path('tests/dma3j.py')
    fw=Path('firmware')
    modules=[fw/(s+'.c') for s in
             'adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()]
    opts=['gcc','-std=c11','-O2','-Ifirmware','-DDSP_EXPERIMENT','-DAUTO_SYNC',
          '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
    probe=tmp/'probe.exe'
    ref=tmp/'standard.exe'
    (tmp/'probe.c').write_text(PROBE)
    sp.run([*opts,'-DHP_ADAPTIVE_INDEPENDENT','-DDSP_FAST',tmp/'probe.c',*modules,'-o',probe],check=True)
    sp.run([*opts,'-DHP_ADAPTIVE_REPLAY',fw/'main.c',*modules,'-o',ref],check=True)
    def run(exe,*args):
        return sp.run([exe,path,*map(str,args)],capture_output=True,timeout=60)
    host=Path('build/hp_independent_host.exe')
    rtos=Path('build/hp_independent_rtos.exe')
    path=tmp/'samples.bin'
    count=smoke=0
    fixture=None
    for name,data,n,expected in api['cases'](True):
        if name=='fifo49':
            fixture=data
        path.write_bytes(data)
        baseline=run(ref)
        rows=api['frames'](baseline)
        require(sum(k=='E' for k,v in rows)==n,name)
        trailer=[(k,v) for k,v in rows if k in ('F','S')]
        require(len(trailer)==1 and trailer[0][0]==('F' if expected else 'S'),name)
        require(baseline.returncode==int(bool(expected)) and
                (not expected or trailer[0][1][0]==expected),name)
        programs=[host]
        if sys.platform=='win32' and name in ('fifo49','one-quiet','quiet','active-EOF','empty','tail-1','bad-0-1','bad-256-3','doublets'):
            programs.append(rtos)
        for exe in programs:
            p=run(exe)
            info=(exe,name,p.returncode,p.stderr[-200:],p.stdout[-120:])
            require(p.returncode==baseline.returncode and
                    api['normalized'](api['frames'](p))==api['normalized'](rows),info)
            require(b'ADAPT skip=0 cap=0 tx=0 ' in p.stderr,info)
            if exe==rtos:
                smoke+=1
            else:
                count+=1
    print(count,'host fixtures matched standard replay')
    if smoke:
        print(smoke,"Win32 smoke cases passed")
    else:
        print("Win32 smoke cases skipped on this OS")
    path.write_bytes(fixture)
    for i in range(1,5):
        require(run(probe,1,1,0,i).returncode==0,('busy half',i))
    print('4 forced READY/READING refusals preserved both halves across cases')
    for label,dsp,uart,hold,skip,cap,tx,total in [
        ('two-pending-EOF',1,1,1,0,0,0,2),
        ('DSP-2',2,1,0,0,0,0,49),('DSP-3',3,1,0,3,0,0,49),
        ('DSP-16',16,1,0,40,0,0,49),('UART-held',1,16,0,0,0,0,150),
        ('TX-full',1,1000,0,0,0,22,150),('capture-full',1000,1,0,125,22,0,128),
        ('overrun',1,1,1,0,0,0,2)]:
        data=api['stream'](150,250,30,False)[:37500*4] if total>=128 else fixture
        if label=='two-pending-EOF':
            data=data[:512*4]
        path.write_bytes(data)
        p=run(probe,dsp,uart,hold,0)
        over=label=='overrun'
        rc=8 if over else int(bool(skip or cap or tx))
        info=(label,p.returncode,p.stderr,p.stdout[-120:])
        require(p.returncode==rc,info)
        if over:
            require(b'OVR block=2 state=READY' in p.stderr,info)
        m=re.search(rb'ADAPT skip=(\d+) cap=(\d+) tx=(\d+) total=(\d+) peak=(\d+)',p.stderr)
        require(m and tuple(map(int,m.groups()[:4]))==(skip,cap,tx,total),info)
        rows=api['frames'](sp.CompletedProcess([],int(bool(rc)),p.stdout,p.stderr))
        require(sum(k=='E' for k,v in rows)==total-tx,info)
        if rc:
            require(rows[-1][0]=='F' and all(k=='E' for k,v in rows[:-1]),info)
            flags,peak,lost=rows[-1][1]
            require(lost==cap+tx and bool(flags&512)==bool(cap or tx or over)
                    and bool(flags&4096)==bool(skip),info)
        else:
            require(api['normalized'](rows)==api['normalized'](api['frames'](run(ref))),info)
        print(label,'PASS')
    print('DMA-3X functional checks passed. No target timing claim.')

if __name__=='__main__':
    with TemporaryDirectory(prefix='hp3x_') as d:
        main(Path(d).resolve())
