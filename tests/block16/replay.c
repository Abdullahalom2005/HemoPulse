#include "acquisition.h"
extern unsigned tick;
void block16(const Sample *,unsigned);
_Alignas(4) Sample input_half[256];
_Static_assert(sizeof(Pulse)==32, "unexpected pulse layout");
__attribute__((noinline)) void process_half(unsigned n){
#ifdef REFERENCE
    for(unsigned i=0;i<n;i++){
        capture(input_half[i]);
        if(input_half[i].z>4095 || input_half[i].s>4095){fault|=INPUT_ERROR;break;}
    }
#else
    for(unsigned i=0;i<n;i+=16){
        block16(input_half+i,n-i<16?n-i:16);
        if(fault&INPUT_ERROR)break;
    }
#endif
}
#include "noise.h"
#if !defined(BARE) || defined(QUALITY)
static int finish_run(void){
    if(fault&HIGH_NOISE){
        frame("F,%u,%u,%u",fault|stats.flags|(lost?LOSS:0),peak,lost);
        return 1;
    }
    summary(fault,peak,lost);
    return (lost||((fault|stats.flags)&(ZFAIL|SFAIL|INPUT_ERROR|NO_WAVE|CAPTURE_STALLED)))?1:0;
}
#endif
#ifndef BARE
int main(int argc,char **argv){
    if(argc!=3)return 2;
    FILE *src=fopen(argv[1],"rb"),*trace=fopen(argv[2],"wb");
    if(!src || !trace)return 2;
    size_t bytes;
    while((bytes=fread(input_half,1,sizeof input_half,src))){
        unsigned n=bytes/4;
        process_half(n);
        unsigned hdr[]={tick,fault,active,in-out,lost};
        if(fwrite(hdr,1,sizeof hdr,trace)!=sizeof hdr)return 3;
        while(out!=in){
            Pulse q=ring[out++%HP_CAPACITY];
            if(fwrite(&q,1,sizeof q,trace)!=sizeof q)return 3;
            Event e=decide(q); record_event(e);emit(e);
        }
        if(bytes%4)fault|=INPUT_ERROR;
        if(fault&INPUT_ERROR)break;
    }
    if(ferror(src)||!tick||active)fault|=INPUT_ERROR;
    if(fclose(trace)||fclose(src))return 3;
    return finish_run();
}
#endif
#ifdef BARE
Event tx[128];
unsigned put,get,txlost;
__attribute__((noinline)) void classify_half(void){
    while(out!=READ(in)){
        Event e=decide(ring[out%HP_CAPACITY]);
        WRITE(out,out+1);
        record_event(e);
        if(put-READ(get)<HP_CAPACITY){
            tx[put%HP_CAPACITY]=e;
            WRITE(put,put+1);
        }else txlost++;
    }
}
#endif
