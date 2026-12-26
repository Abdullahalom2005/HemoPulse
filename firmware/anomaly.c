#include "dsp.h"
void monitor(Sample x,int bz,int bs,unsigned *flags){
 if(!x.z||x.z==4095)*flags|=ZFAIL;
 if(!x.s||x.s==4095)*flags|=SFAIL;
 if(abs(bz-512*Q)>64*Q)*flags|=ZDRIFT;
 if(abs(bs-512*Q)>64*Q)*flags|=SDRIFT;
}


// Only use trustworthy consecutive windows for rate and width comparisons.
// A rejected event breaks the interval chain without changing the baseline.
void track_timing(Stats *b,Event e){
    if(e.qc || e.kind==UNKNOWN || e.kind==AXIS){
        b->interrupted=1;
        return;
    }
    if(b->interrupted){
        b->interrupted=0;
        b->last=e.t;
        if(!b->timed)b->timed=1;
        return;
    }
    unsigned dt=e.t-b->last;
    if(b->timed && b->timed<=63){
        b->gap+=dt;
        b->width+=e.w;
    }else if(b->timed>63 && dt*63ULL>2ULL*b->gap &&
             e.w*63LL>b->width*3LL/2)b->flags|=CLOG;
    if(b->timed<64)b->timed++;
    b->last=e.t;
}
