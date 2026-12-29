// Windows instrumentation only. Timing arrays are outside the firmware.
#include <windows.h>
#include <assert.h>
#include <string.h>
#include "pipeline.h"
#include "channel_sync.h"

static unsigned ends[20000], emitted[20000];
static long long freq, block[20000], event[20000];
static long long now(void){
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    return t.QuadPart;
}
static int order(const void *a,const void *b){
    long long x=*(const long long *)a, y=*(const long long *)b;
    return (x>y)-(x<y);
}
static long long report(const char *name,long long *samples,unsigned n){
    assert(n);
    long long total=0;
    for(unsigned i=0;i<n;i++)total+=samples[i];
    qsort(samples,n,sizeof(*samples),order);
    printf("%s,%u,%lld,%lld,%lld,",name,n,total*1000000000LL/freq/n,
           samples[(99*n-1)/100]*1000000000LL/freq,samples[n-1]*1000000000LL/freq);
    return total;
}
int main(int argc,char **argv){
    if(argc!=3 || !freopen(argv[1],"rb",stdin))return 2;
    // Pin only this short benchmark, never change global CPU configuration.
    // Leave CPU 0 to the OS. Use a non-realtime priority.
    DWORD_PTR available,system;
    if(!GetProcessAffinityMask(GetCurrentProcess(),&available,&system))return 4;
    DWORD_PTR core=1,allowed=available;
    while(available>>1){available>>=1; core<<=1;}
    if(allowed&16)core=16;
    if(!SetThreadAffinityMask(GetCurrentThread(),core) ||
       !SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_HIGHEST))return 4;
    // Pre-touch timer storage so a first page fault is outside the kernels.
    memset(block,0,sizeof block);
    memset(event,0,sizeof event);
    LARGE_INTEGER rate;
    QueryPerformanceFrequency(&rate);
    freq=rate.QuadPart;
    // Keep disk reads and page faults out of the replay interval.
    static Sample input[20000*256];
    unsigned length=fread(input,sizeof(Sample),20000*256,stdin);
    assert(feof(stdin) && !ferror(stdin));
    // Warm up the measurement clock before starting the unbroken stream.
    long long warm=now();
    while(now()-warm<freq/20){}

    unsigned nb=0,ne=0,n,pairs=0;
    while(pairs<length){
        Sample *x=input+pairs;
        n=length-pairs<256?length-pairs:256;
        pairs+=n;
        assert(nb<20000);
        long long begin=now();
        for(unsigned i=0;i<n;i+=32){
            unsigned len=n-i<32?n-i:32;
            for(unsigned j=0;j<len;j++){
                if(x[i+j].z>4095 || x[i+j].s>4095)return 3;
                capture(x[i+j]);
            }
            service_sync(x+i,len);
        }
        block[nb++]=now()-begin;
        while(out!=in){
            assert(ne<20000);
            Event events[3];
            long long t=now();
            int count=classify_next(events);
            event[ne++]=now()-t;
            assert(count>0);
        }
        ends[nb-1]=ne;
        emitted[nb-1]=stats.total;
    }
    // Serialize only after measuring, before report sorts the samples.
    FILE *trace=fopen(argv[2],"w");
    assert(trace);
    unsigned j=0,last=0;
    for(unsigned i=0;i<nb;i++){
        long long work=0;
        unsigned start=j;
        while(j<ends[i])work+=event[j++];
        fprintf(trace,"%lld,%lld,%u,%u\n",block[i]*1000000000LL/freq,
                work*1000000000LL/freq,j-start,emitted[i]-last);
        last=emitted[i];
    }
    assert(!fclose(trace));
    assert(!active && !lost && !fault && !ferror(stdin));
    long long ticks=report("dma_half",block,nb);
    ticks+=report("classify_window",event,ne);
    printf("%lld,%u\n",ticks*50000000000LL/freq/pairs,stats.total);
}
