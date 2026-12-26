"""DMA-3S: independently paced virtual DMA, integrated FAST replay functions.
Finite valid ADC streams. Single-threaded event order, NOT ISR or RTOS timing.
One pair every 16 simulated cycles. Delay and reading time are inputs, not
estimated from instruction hooks. Classification and UART drain on selected
half boundaries in zero model time. A release wins a deadline tie.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import runpy, subprocess as sp, re
C=r'''
#include <assert.h>
#include <string.h>
typedef unsigned long long Time;
static Time now,ready_at,end_at;
static unsigned left,pending;
static void advance(Time until,int equal);
#define main desktop_main
#include "paced_main.c"
#undef main

/* Stage only into a FREE half. No classifier or telemetry credit. */
static void reserve_next(void){
    if(!left)return;
    Sample *buf=dma_begin(produced);
    if(!buf){
        unsigned state=READ(halves[produced%2].state);
        assert(produced>=2 && (state==DMA_READY || state==DMA_READING));
        fprintf(stderr,"OVR %u %s %llu\n",produced-2,
                state==DMA_READY?"READY":"READING",ready_at);
        exit(8);
    }
    pending=left<256?left:256;
    assert(fread(buf,sizeof(Sample),pending,stdin)==pending);
    left-=pending;
    ready_at+=16ULL*pending;
}
static void advance(Time until,int equal){
    while(pending && (ready_at<until || (equal && ready_at==until))){
        assert(dma_complete(produced,pending));
        pending=0;
        reserve_next();
    }
    now=until;
}
int main(int argc,char **argv){
    assert(argc==8 && freopen(argv[1],"rb",stdin));
    left=strtoul(argv[2],NULL,10);
    unsigned at=atoi(argv[3]),delay=atoi(argv[4]),cost=atoi(argv[5]);
    unsigned cls=atoi(argv[6]),uart=atoi(argv[7]);
    assert(left && cost && cls && uart);
    reserve_next();
    while(pending || consumed!=produced){
        if(consumed==produced)advance(ready_at,1);
        unsigned k=consumed;
        advance(now+(k==at?delay:0),1);
        end_at=now+(k==at?cost:2048);
        /* The half stays READING during its synthetic service interval.
           Actual sample processing is atomic at the end of this interval. */
        assert(dma_consume(k));
        advance(now,1);
        if(consumed%cls==0)Classify_Task(NULL);
        if(consumed%uart==0)Telemetry_Task(NULL);
    }
    assert(!active && !left && consumed==produced && !ferror(stdin));
    assert(READ(halves[0].state)==DMA_FREE && READ(halves[1].state)==DMA_FREE);
    fprintf(stderr,"HALVES %u ",consumed);
    done=1;
    Classify_Task(NULL);
    Telemetry_Task(NULL);
    return 9;
}
'''
def check(ok,msg):
    if not ok:raise RuntimeError(msg)

def main(tmp):
    api=runpy.run_path('tests/dma3j.py')
    fw=Path('firmware').resolve()
    s=(fw/'main.c').read_text()
    hook='WRITE(h->state,DMA_READING);'
    check(s.count(hook)==1,'Review dma_consume first')
    (tmp/'paced_main.c').write_text(s.replace(hook,hook+' advance(end_at,0);'))
    (tmp/'paced.c').write_text(C)
    units='adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'
    flags=['gcc','-O2','-std=c11','-I'+str(fw),'-D__USE_MINGW_ANSI_STDIO=1',
           '-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC','-DSHARED_GUARD',
           '-DOVERLAP','-DWAVE_SLOTS=3','-DDSP_FAST']
    for src,name in [(fw/'main.c','base.exe'),('paced.c','paced.exe')]:
        sp.run([*flags,src,*[fw/(f+'.c') for f in units.split()],'-o',name],cwd=tmp,check=True)
    stream=api['stream']
    count=0
    def case(label,data,at=0,delay=0,cost=2048,cls=1,tx=1,busy=None,loss=None):
        nonlocal count
        path=tmp/'in.bin'
        path.write_bytes(data)
        pairs=len(data)//4
        p=sp.run([tmp/'paced.exe',path,*map(str,(pairs,at,delay,cost,cls,tx))],
                 capture_output=True,timeout=90)
        diag=p.stderr.decode().strip()
        info=(label,p.returncode,diag,p.stdout[-120:])
        if busy:
            check(p.returncode==8 and diag==f'OVR {at} {busy} {(at+2)*4096}',info)
            check(all(k=='E' for k,v in api['frames'](sp.CompletedProcess([],0,p.stdout,b''))),info)
        else:
            rows=api['frames'](p)
            m=re.fullmatch(r'HALVES (\d+) ADAPT skip=(\d+) cap=(\d+) tx=(\d+) total=(\d+) peak=(\d+)',diag)
            check(m,info)
            halves,skip,cap,drop,total,peak=map(int,m.groups())
            check(halves==(pairs+255)//256 and sum(k=='E' for k,v in rows)==total-drop,info)
            if loss:
                check((skip,cap,drop)==loss and p.returncode==1,info)
                check(rows[-1][0]=='F' and all(k=='E' for k,v in rows[:-1]),info)
                flags,depth,lost=rows[-1][1]
                check(depth==peak and lost==cap+drop and bool(flags&512)==bool(lost)
                      and bool(flags&4096)==bool(skip),info)
            else:
                ref=sp.run([tmp/'base.exe',path],check=True,capture_output=True,timeout=90)
                check(not (skip or cap or drop or p.returncode) and any(k=='S' for k,v in rows),info)
                check(api['normalized'](rows)==api['normalized'](api['frames'](ref)),info)
        count+=1
        print(label,diag,flush=True)
    for name,n,gap,pair in [('steady',10000,500,False),('burst',2000,250,False),('doublet',2000,250,True)]:
        case(name,stream(n,gap,30,pair)[:n*gap*4])
    case('partial',stream(49,250,30,False))
    case('exact',stream(2048,250,30,False)[:512000*4])
    data=stream(150,250,30,False)[:37500*4]
    for at in (0,1,16,17):
        for d,c,b in [(0,4095,None),(0,4096,None),(0,4097,'READING'),
                      (4096,1,'READY'),(2048,2048,None),(2049,2048,'READING')]:
            case(f'half-{at} delay={d} cost={c}',data,at,d,c,busy=b)
    case('TX-held',data,tx=16)
    case('TX-full',data,tx=1000,loss=(0,0,22))
    fixture=next(api['cases'](False))[1]
    case('DSP-2',fixture,cls=2)
    case('DSP-3',fixture,cls=3,loss=(3,0,0))
    case('DSP-16',fixture,cls=16,loss=(40,0,0))
    case('capture-full',data,cls=1000,loss=(125,22,0))
    print(count,'DMA-3S checks passed including expected faults. Deterministic model only.')

if __name__=='__main__':
    with TemporaryDirectory(prefix='hp3s_') as folder:main(Path(folder).resolve())
