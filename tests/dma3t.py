"""DMA-3T. Two native threads, preloaded valid input, no FreeRTOS or physical timing.
Test-only memory checks run while each DMA half is owned. Forced interleavings
are separate from free-running trials. A paced collision fails that trial.
Usage: python -B tests/dma3t.py --trials 3 --period-us 5000
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, os, runpy, subprocess as sp
C=r'''
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <string.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#ifdef _WIN32
#include <windows.h>
#include <process.h>
static uint64_t frequency;
static uint64_t micros(void){
    LARGE_INTEGER t; QueryPerformanceCounter(&t);
    uint64_t v=(uint64_t)t.QuadPart;
    return v/frequency*1000000+(v%frequency)*1000000/frequency;
}
static void relax_cpu(void){Sleep(0);}
#else
#include <time.h>
#include <pthread.h>
static uint64_t micros(void){
    struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000+t.tv_nsec/1000;
}
static void relax_cpu(void){struct timespec t={0,30000};nanosleep(&t,NULL);}
#endif
#define REQUIRE(x) do{if(!(x)){fprintf(stderr,"protocol check failed at %d\n",__LINE__);abort();}}while(0)
static void reading(unsigned block);
#define main desktop_main
#include "thread_main.c"
#undef main

static Sample *source;
static unsigned pairs,blocks,period,mode,target;
static uint64_t pub[2],late[2];
static unsigned start_signal,held,collision;
static void check_content(unsigned k){
    unsigned n=pairs-k*HALF;
    if(n>HALF)n=HALF;
    REQUIRE(halves[k%2].count==n);
    REQUIRE(!memcmp(dma[k%2],source+k*HALF,n*sizeof(Sample)));
}
static void hold(unsigned k){
    check_content(k);
    WRITE(held,1u);
    while(!READ(collision))relax_cpu();
    check_content(k);
}
static void reading(unsigned k){
    check_content(k);
    if(mode==2 && k==target)hold(k);
}
static void feed(void){
    while(!READ(start_signal))relax_cpu();
    uint64_t origin=micros();
    for(unsigned k=0;k<blocks;k++){
        /* Only forced tests coordinate interleaving. Normal feed never
           checks consumer progress, waits for a free slot or retries. */
        if(mode && k==target+1)while(!READ(held))relax_cpu();
        if(mode && k>=2 && k<=target+1)
            while(READ(halves[k%2].state)!=DMA_FREE)relax_cpu();
        Sample *dst=dma_begin(k);
        if(!dst){
            if(mode){
                REQUIRE(k==target+2);
                REQUIRE(READ(halves[target%2].state)==(mode==1?DMA_READY:DMA_READING));
                check_content(target);
            }
            WRITE(collision,k+1);
            return;
        }
        unsigned n=pairs-k*HALF;
        if(n>HALF)n=HALF;
        memcpy(dst,source+k*HALF,n*sizeof(Sample));
        if(!mode){
            uint64_t deadline=origin+((uint64_t)k*HALF+n)*period/HALF;
            while(micros()<deadline)relax_cpu();
        }
        pub[k%2]=micros()-origin;
        uint64_t due=((uint64_t)k*HALF+n)*period/HALF;
        late[k%2]=pub[k%2]>due?pub[k%2]-due:0;
        REQUIRE(dma_complete(k,n));
    }
}
#ifdef _WIN32
static unsigned __stdcall sender(void *arg){(void)arg;feed();return 0;}
#else
static void *sender(void *arg){(void)arg;feed();return NULL;}
#endif
int main(int argc,char **argv){
    REQUIRE(argc==6);
    FILE *file=fopen(argv[1],"rb");
    REQUIRE(file);
    pairs=(unsigned)strtoul(argv[2],NULL,10);
    period=(unsigned)strtoul(argv[3],NULL,10);
    mode=(unsigned)atoi(argv[4]);target=(unsigned)atoi(argv[5]);
    REQUIRE(pairs && pairs<=5000000 && period && mode<=2);
    blocks=(pairs+HALF-1)/HALF;
    REQUIRE(!mode || target+2<blocks);
    source=malloc(pairs*sizeof(Sample));
    REQUIRE(source && fread(source,sizeof(Sample),pairs,file)==pairs);
    fclose(file);
#ifdef _WIN32
    LARGE_INTEGER f; REQUIRE(QueryPerformanceFrequency(&f));frequency=f.QuadPart;
    HANDLE worker=(HANDLE)_beginthreadex(NULL,0,sender,NULL,0,NULL);
    REQUIRE(worker);
#else
    pthread_t worker; REQUIRE(!pthread_create(&worker,NULL,sender,NULL));
#endif
    WRITE(start_signal,1u);
    while(consumed<blocks && !READ(collision)){
        unsigned k=consumed;
        if(READ(halves[k%2].state)!=DMA_READY){relax_cpu();continue;}
        if(mode==1 && k==target){hold(k);break;}
        REQUIRE(dma_consume(k));
        if(READ(collision))break;
        Classify_Task(NULL);
        Telemetry_Task(NULL);
    }
#ifdef _WIN32
    REQUIRE(WaitForSingleObject(worker,5000)==WAIT_OBJECT_0);
    CloseHandle(worker);
#else
    REQUIRE(!pthread_join(worker,NULL));
#endif
    free(source);
    if(READ(collision)){
        fprintf(stderr,"OVR attempted=%u consumed=%u mode=%u\n",READ(collision)-1,consumed,mode);
        if(!mode){
            unsigned old=(READ(collision)-3)%2;
            fprintf(stderr,"publish gap %lu us, lateness %lu then %lu us (clock sampled before publish)\n",
                (unsigned long)(pub[1-old]-pub[old]),(unsigned long)late[old],(unsigned long)late[1-old]);
        }
        return 8;
    }
    REQUIRE(!mode && produced==blocks && consumed==blocks && !active);
    REQUIRE(READ(halves[0].state)==DMA_FREE && READ(halves[1].state)==DMA_FREE);
    done=1;Classify_Task(NULL);Telemetry_Task(NULL);return 9;
}
'''
def check(ok,msg):
    if not ok:raise RuntimeError(msg)

def main(tmp,args):
    api=runpy.run_path('tests/dma3j.py')
    fw=Path('firmware').resolve()
    text=(fw/'main.c').read_text()
    mark='WRITE(h->state,DMA_READING);'
    check(text.count(mark)==1,'Review DMA state transitions')
    (tmp/'thread_main.c').write_text(text.replace(mark,mark+' reading(block);'))
    (tmp/'probe.c').write_text(C)
    units='adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'
    flags=['gcc','-O2','-std=c11','-I'+str(fw),'-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT',
           '-DAUTO_SYNC','-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3','-DDSP_FAST']
    if os.name!='nt':flags.append('-pthread')
    for name,src in [('base',fw/'main.c'),('probe','probe.c')]:
        sp.run([*flags,src,*[fw/(x+'.c') for x in units.split()],'-o',name+'.exe'],cwd=tmp,check=True)
    path=tmp/'stream.bin'
    def launch(data,mode=0,target=0):
        return sp.run([tmp/'probe.exe',path,str(len(data)//4),str(args.period_us),str(mode),str(target)],
                      cwd=tmp,timeout=15+len(data)*args.period_us/1024000000,capture_output=True)
    fifo=next(api['cases'](False))[1]
    path.write_bytes(fifo)
    for mode,state in [(1,'READY'),(2,'READING')]:
        for target in (0,1):
            p=launch(fifo,mode,target)
            expected=f'OVR attempted={target+2} consumed={target+(mode==2)} mode={mode}'
            check(p.returncode==8 and p.stderr.decode().strip()==expected,(state,p.returncode,p.stderr))
            check(all(k=='E' for k,v in api['frames'](sp.CompletedProcess([],0,p.stdout,b''))),state)
            print('forced',state,'half',target,'refused reuse, contents preserved',flush=True)
    stream=api['stream']
    cases=[('fifo49',fifo),('10k',stream(32,500,30,False)[:64000]),
           ('20k',stream(64,250,30,False)[:64000]),('doublets',stream(64,250,30,True)[:64000]),
           ('tail',stream(49,250,30,False))]
    failures=0
    for name,data in cases:
        path.write_bytes(data)
        base=sp.run([tmp/'base.exe',path],cwd=tmp,capture_output=True,check=True,timeout=10)
        check(any(k=='S' and v[2]==0 for k,v in api['frames'](base)),name)
        check(b'skip=0 cap=0 tx=0 ' in base.stderr,base.stderr)
        for trial in range(args.trials):
            p=launch(data)
            if p.returncode==8:
                failures+=1
                print(name,trial+1,'FAIL paced collision',p.stderr.decode().strip(),flush=True)
                continue
            check((p.returncode,p.stdout,p.stderr)==(0,base.stdout,base.stderr),
                  (name,trial+1,p.returncode,p.stderr,p.stdout[-100:]))
            print(name,trial+1,'PASS',p.stderr.decode().strip(),flush=True)
    print('4 forced checks passed;',len(cases)*args.trials,'paced trials;',failures,
          'collisions at',args.period_us,'us per full half. Native scheduling only.')
    if failures:raise SystemExit(1)
    print('DMA-3T PASS. No hardware throughput or FreeRTOS timing claim.')
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--period-us',type=int,default=5000)
    ap.add_argument('--trials',type=int,default=3)
    args=ap.parse_args()
    if not (1<=args.period_us<=100000 and 1<=args.trials<=1000):ap.error('invalid period or trials')
    with TemporaryDirectory(prefix='hp3t_') as folder:main(Path(folder).resolve(),args)
