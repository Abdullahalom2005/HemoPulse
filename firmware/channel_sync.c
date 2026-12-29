// Causal optical-lag tracker. No generator labels, heap or floating point.
#include "dsp.h"
#include "channel_sync.h"

enum { WINDOW=64, PRE=8, MAX_LAG=10 };
static Sample pairs[WINDOW];
static unsigned written, remaining, observations, latest, primed;
static int base_z,base_s;

// Compare both shapes after rescaling by peak height. Use the median of
// three to reduce the influence of single-sample interference.
static int middle(int a,int b,int c){
    if(a>b){int t=a;a=b;b=t;}
    return b<c ? b : (a>c ? a : c);
}

static void estimate(void){
    int z[WINDOW],s[WINDOW],hz=0,hs=0;
    for(unsigned i=1;i<WINDOW-1;i++){
        Sample a=pairs[(written+i-1)&63], b=pairs[(written+i)&63], c=pairs[(written+i+1)&63];
        z[i]=middle(a.z,b.z,c.z)-base_z;
        s[i]=middle(a.s,b.s,c.s)-base_s;
        if(z[i]>hz)hz=z[i];
        if(s[i]>hs)hs=s[i];
    }
    // Weak and truncated anchors cannot establish alignment.
    if(hz<240 || hs<120 || z[52]>hz/5 || s[62]>hs/5)return;
    int best=INT_MAX;
    unsigned choice=0;
    for(unsigned lag=0;lag<=MAX_LAG;lag++){
        int cost=0;
        for(int i=1;i<=52;i++){
            // Each product <= 4095^2. The full absolute sum fits int32.
            cost+=abs(z[i]*hs-s[i+lag]*hz);
        }
        if(cost<best){best=cost;choice=lag;}
    }
    // Reject severe shape mismatch (over five peak-equivalents of error).
    if(best>5*hz*hs)return;
    latest=choice;
    observations++;
#ifdef SYNC_LOG
    fprintf(stderr,"%u,%u\n",written,latest);
#endif
}

static void sync_step(Sample x,int bz,int bs){
    pairs[written&63]=x;
    if(++written>PRE)primed=1;
    if(remaining){
        if(--remaining==0)estimate();
    }else if(primed && (int)x.z-bz>180){
        base_z=bz;
        base_s=bs;
        remaining=WINDOW-PRE-1;
    }
}

unsigned sync_block(const Sample *block,unsigned count,int bz,int bs){
    for(unsigned i=0;i<count;i++)sync_step(block[i],bz,bs);
    return observations?latest:0;
}
