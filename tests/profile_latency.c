// Windows host only. All large timing arrays belong to the benchmark.
#include <windows.h>
#include <assert.h>
#include "acquisition.h"
#include "channel_sync.h"
#include "overlap.h"
#include "reconstruction.h"
#include "templates.h"

enum { GROUPS=1024, PERIOD=256, CALLS=GROUPS*PERIOD };
static long long freq,elapsed[CALLS];
#ifndef RECONSTRUCT
static long long blocks[CALLS/32],decisions[GROUPS*4];
#ifdef AUTO_SYNC
static long long syncs[CALLS/32];
#endif
#endif
static long long now(void){
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    return t.QuadPart;
}
static int compare(const void *a,const void *b){
    long long x=*(const long long*)a,y=*(const long long*)b;
    return (x>y)-(x<y);
}
static void report(const char *name,long long *values,int n){
    assert(n>0);
    long long sum=0;
    for(int i=0;i<n;i++)sum+=values[i];
    qsort(values,n,sizeof(*values),compare);
    printf("%s,%d,%ld,%ld,%ld\n",name,n,(long)(sum*1000000000LL/freq/n),
        (long)(values[(99*n-1)/100]*1000000000LL/freq),
        (long)(values[n-1]*1000000000LL/freq));
}

#ifdef RECONSTRUCT
void publish(void){}
static void windows_profile(int weak){
    int count=0;
    for(int run=0;run<20;run++)for(int n=10;n<=56;n++)for(int shape=0;shape<3;shape++){
        Pulse input={.n=n},parts[3];
        for(int i=0;i<n;i++){
            int a=templates[24+shape][32*i/n]*5;
            int b=i<n/4?0:templates[24+shape][32*(i-n/4)/n]/2;
            if(weak){a/=16;b/=2;}
            int z=(a+b)*Q,s=(65*a+115*b)/100*Q;
            overlap_sample(i,z,s);
            if(z>input.h)input.h=z;
            if(s>input.s)input.s=s;
            input.sum+=z;
        }
        int method;
        long long t=now();
        int k=reconstruct(input,parts,&method);
        for(int i=0;i<k;i++){
            Quality q=quality(parts[i],3*Q,0,0,method);
            record_event(qualify(decide(parts[i]),q.score));
        }
        elapsed[count++]=now()-t;
    }
    report(weak?"weak_window_pipeline":"window_pipeline",elapsed,count);
}
#else
static void capture_profile(int individual){
    int count=0,nb=0,ne=0;
    for(int g=0;g<GROUPS;g++){
        Sample x[PERIOD];
        int index=g%27,width=16+2*(index/3);
        for(int j=0;j<PERIOD;j++){
            int i=j-48;
            int pulse=i>=0 && i<width?templates[index][i]*(g%3?5:1):0;
            x[j]=(Sample){510+(j+g)%5+pulse,510+(j*3+g)%5+65*pulse/100};
        }
        for(int j=0;j<PERIOD;j+=32){
            long long t=now();
            if(individual){
                for(int i=j;i<j+32;i++){
                    long long t0=now();
                    capture(x[i]);
                    elapsed[count++]=now()-t0;
                }
            }else{
                for(int i=j;i<j+32;i++)capture(x[i]);
                blocks[nb]=now()-t;
            }
#ifdef AUTO_SYNC
            t=now();
            service_sync(x+j,32);
            syncs[nb]=now()-t;
#endif
            nb++;
            while(out!=in){
                Pulse source=ring[out%HP_CAPACITY];
                WRITE(out,out+1);
#ifdef OVERLAP
                Pulse parts[3];
                if(source.s)overlap_split(&source,parts);
#endif
                t=now();
                Event e=decide(source);
                record_event(e);
                assert(ne<GROUPS*4);
                decisions[ne++]=now()-t;
            }
        }
    }
    assert(!lost && !fault && ne==GROUPS);
    if(individual)report("capture_one",elapsed,count);
    else{
        report("capture_32",blocks,nb);
#ifdef AUTO_SYNC
        report("sync_32",syncs,nb);
#endif
        report("decide_record",decisions,ne);
    }
}
#endif

int main(void){
    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    freq=f.QuadPart;
    for(int i=0;i<10000;i++){
        long long t=now();
        elapsed[i]=now()-t;
    }
    report("timer_pair",elapsed,10000);
#ifdef RECONSTRUCT
    windows_profile(0);
    windows_profile(1);
#else
    capture_profile(0);
    capture_profile(1);
#endif
    return 0;
}
