"""Diagnostic extension to dma3t.py. Run from repository root.
Timestamps in tenths of a microsecond. Native threads, file replay only.
The producer's failed acquisition load is authoritative. Timestamps sample
near transitions, may overlap, and add overhead. No hardware latency claim.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import argparse
import dma3t as t

def edit(s,a,b):
    t.check(s.count(a)==1,'Check instrumentation anchor '+repr(a))
    return s.replace(a,b)

def instrument(tmp,period):
    c=t.C
    c=edit(c,'v/frequency*1000000+(v%frequency)*1000000/frequency',
             'v/frequency*10000000+(v%frequency)*10000000/frequency')
    c=edit(c,'t.tv_sec*1000000+t.tv_nsec/1000','t.tv_sec*10000000+t.tv_nsec/100')
    c=edit(c,'#include "thread_main.c"',r'''
/* Separate producer and consumer logs. Inspect only after joining. */
typedef struct {uint64_t before,after,deadline;} Pub;
typedef struct {uint64_t start,end,dsp,uart;} Work;
static Pub publog[512];
static Work worklog[512];
static unsigned refused;
static uint64_t refused_at;
#include "traced_main.c"
static long delta(uint64_t stamp,uint64_t origin){
    if(!stamp)return -99999999;
    return stamp>=origin?(long)(stamp-origin):-(long)(origin-stamp);
}
static void report_collision(unsigned k){
    REQUIRE(k>=2 && (refused==DMA_READY || refused==DMA_READING));
    unsigned idx=k-2;
    Pub x=publog[idx],y=publog[idx+1];
    Work a=worklog[idx],b=idx?worklog[idx-1]:(Work){0};
    uint64_t z=x.before;
    fprintf(stderr,"victim=%u state=%s before=0 after=%ld nextBefore=%ld nextAfter=%ld refuse=%ld late=%ld/%ld\n",
      idx,refused==DMA_READY?"READY":"READING",delta(x.after,z),delta(y.before,z),
      delta(y.after,z),delta(refused_at,z),delta(x.before,x.deadline),delta(y.before,y.deadline));
    fprintf(stderr,"prevFree=%ld prevDSPend=%ld prevUARTend=%ld readStart=%ld free=%ld\n",
      delta(b.end,z),delta(b.dsp,z),delta(b.uart,z),delta(a.start,z),delta(a.end,z));
}
''')
    c=edit(c,'blocks=(pairs+HALF-1)/HALF;',f'blocks=(pairs+HALF-1)/HALF; REQUIRE(blocks<512);period={period}u;')
    c=edit(c,'REQUIRE(dma_complete(k,n));','''publog[k].deadline=origin+due;
        publog[k].before=micros();
        REQUIRE(dma_complete(k,n));
        publog[k].after=micros();''')
    c=edit(c,'        Classify_Task(NULL);\n        Telemetry_Task(NULL);','''        Classify_Task(NULL);
        worklog[k].dsp=micros();
        Telemetry_Task(NULL);
        worklog[k].uart=micros();''')
    a=c.index('            unsigned old=(READ(collision)')
    b=c.index('        }',a)
    c=c[:a]+'            report_collision(READ(collision)-1);\n'+c[b:]
    s=Path('firmware/main.c').read_text()
    s=edit(s,'if(block!=produced || READ(h->state)!=DMA_FREE)return NULL;',
        '''REQUIRE(block==produced);
 unsigned observed=READ(h->state);
 if(observed!=DMA_FREE){refused=observed;refused_at=micros();return NULL;}''')
    s=edit(s,'WRITE(h->state,DMA_READING);','WRITE(h->state,DMA_READING);worklog[block].start=micros();reading(block);')
    s=edit(s,'consumed++;\n WRITE(h->state,DMA_FREE);','consumed++;\n WRITE(h->state,DMA_FREE);worklog[block].end=micros();')
    (tmp/'traced_main.c').write_text(s)
    return c

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--period-us',type=float,default=51.2)
    ap.add_argument('--trials',type=int,default=5)
    args=ap.parse_args()
    if not (1<=args.period_us<=10000 and 1<=args.trials<=100):ap.error('invalid settings')
    units=round(args.period_us*10)
    if abs(units-args.period_us*10)>0.000001:ap.error('use tenths of a microsecond')
    print('Period',units/10,'us. Trace units 0.1 us. -99999999 means absent.',flush=True)
    original=t.C
    with TemporaryDirectory(prefix='hp3v_') as d:
        try:
            tmp=Path(d).resolve()
            t.C=instrument(tmp,units)
            t.main(tmp,SimpleNamespace(period_us=units/10,trials=args.trials))
        finally:t.C=original
    print('DMA-3V completed without paced collisions.')
if __name__=='__main__':main()
