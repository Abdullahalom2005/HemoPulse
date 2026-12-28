// Windows instrumentation only. Timing arrays are outside the firmware.
#include <windows.h>
#include <assert.h>
#include "pipeline.h"
#include "channel_sync.h"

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
    if(argc!=2 || !freopen(argv[1],"rb",stdin))return 2;
    LARGE_INTEGER rate;
    QueryPerformanceFrequency(&rate);
    freq=rate.QuadPart;
    Sample x[256];
    unsigned nb=0,ne=0,n,pairs=0;
    while((n=fread(x,sizeof(Sample),256,stdin))){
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
    }
    assert(!active && !lost && !fault && !ferror(stdin));
    long long ticks=report("dma_half",block,nb);
    ticks+=report("classify_window",event,ne);
    printf("%lld,%u\n",ticks*50000000000LL/freq/pairs,stats.total);
}
