// Member 2 experimental alternative to acquisition.c. Link exactly one detector.
#include "acquisition.h"
#ifdef OVERLAP
#include "overlap.h"
#endif
#ifdef AUTO_SYNC
#include "channel_sync.h"
#endif

typedef struct {
    int base, noise, prev, older, sum, history[4], smooth, threshold, peak_sample;
    unsigned unchanged;
} Channel;

static Channel zc = {.base=512*Q, .noise=3*Q, .prev=512, .older=512};
static Channel sc = {.base=512*Q, .noise=3*Q, .prev=512, .older=512};
#ifdef RECONSTRUCT
int window_noise(void){return zc.noise>sc.noise?zc.noise:sc.noise;}
#endif
static unsigned tick, confirm;
static int shape_peak;
static unsigned lag;
static uint16_t history[16];
static int manual;
#ifdef SHARED_GUARD
static int shared_level;
// Track same-sign quiet excursions before delay compensation. Shared noise
// can cross both thresholds together. Limit contamination from pulse edges.
static void track_shared(Sample x){
    if(active || confirm)return;
    int z=x.z*Q-zc.base, s=x.s*Q-sc.base;
    if(abs(z)>24*Q || abs(s)>24*Q)return;
    int common=(abs(z+s)-abs(z-s))/2;
    shared_level+=(common-shared_level)>>7;
}
#endif

// Configure a known optical delay before the first pair. Ten samples = 2 us.
int align_optical(unsigned samples){
    if(tick || samples>10)return 0;
    lag=samples;
    manual=1;
    return 1;
}
static Pulse pending;
unsigned fault;
Pulse p;
int active;

static int median(int a, int b, int c){
    if(a>b){int tmp=a; a=b; b=tmp;}
    return b<c ? b : (a>c ? a : c);
}

static void filter(Channel *c, int raw, unsigned bit){
    if(raw!=c->prev)c->unchanged=0;
    else if(c->unchanged<5000)c->unchanged++;
    if(c->unchanged>=5000)fault|=bit;

    // A local maximum with two much smaller neighbours is a possible impulse.
    // Use the median for triggering and a bounded centre sample for height.
    int m=median(c->older,c->prev,raw);
    int centre=c->prev*Q-c->base;
    int residual=m*Q-c->base;
    int margin=4*c->noise+4*Q+(residual>0 ? residual/4 : 0);
    c->peak_sample=centre>residual+margin ? residual : centre;
    c->older=c->prev;
    c->prev=raw;
    unsigned i=tick&3;
    c->sum+=residual-c->history[i];
    c->history[i]=residual;
    c->smooth=c->sum>>2;
    c->threshold=c->noise+(c->noise>>1)+2*Q;
    if(c->threshold<8*Q)c->threshold=8*Q;
}

static void quiet(Channel *c){
    int d=c->prev*Q-c->base;
    // Limit influence of isolated spikes on baseline and mean absolute deviation.
    int limit=4*c->noise+4*Q;
    if(d>limit)d=limit;
    if(d< -limit)d= -limit;
    c->base+=d>>7;
    c->noise+=(abs(d)-c->noise)>>6;
    if(c->noise>64*Q)c->noise=64*Q;
}

static void accumulate(Pulse *q){
    if(q->n>=96)return;
    int z=zc.peak_sample;
#ifdef OVERLAP
    overlap_sample(q->n,z,sc.peak_sample);
#endif
    q->n++;
    if(z>0)q->sum+=z;
    if(sc.peak_sample>q->s)q->s=sc.peak_sample;
    if(z>q->h)q->h=z;
    // Shape uses the quieter envelope. A noisy sample is not a second peak.
    int y=zc.smooth;
    if(q->n==1)shape_peak=q->valley=y;
    if(q->valley<shape_peak && y-q->valley>q->rise)q->rise=y-q->valley;
    if(y>=shape_peak)q->valley=shape_peak=y;
    else if(y<q->valley)q->valley=y;
}

void capture(Sample x){
    // Observe raw rails before filtering can hide them.
    if(x.z>4095){fault|=ZFAIL; x.z=4095;}
    if(x.s>4095){fault|=SFAIL; x.s=4095;}
    monitor(x,zc.base,sc.base,&fault);
#ifdef SHARED_GUARD
    track_shared(x);
#endif
#ifdef AUTO_SYNC
    if(!manual){
        unsigned next=sync_step(x,zc.base/Q,sc.base/Q);
        // Only change the delay line between pulses. Keep history even at zero lag.
        if(!active && !confirm && abs(zc.smooth)<zc.threshold &&
           abs(sc.smooth)<sc.threshold && abs(x.z*Q-zc.base)<zc.threshold)
            lag=next;
    }
#endif
    history[tick&15]=x.z;
    if(lag){
        x.z=tick<lag ? 512 : history[(tick-lag)&15];
    }
    filter(&zc,x.z,ZFAIL);
    filter(&sc,x.s,SFAIL);
#ifdef SHARED_GUARD
    int raised=8*Q+3*(shared_level>0 ? shared_level : 0);
    if(raised>zc.threshold)zc.threshold=raised;
    if(raised>sc.threshold)sc.threshold=raised;
#endif
    if(active){
        if(zc.smooth<=zc.threshold/2 && sc.smooth<=sc.threshold/2){
#if defined(OVERLAP) && !defined(RECONSTRUCT)
            Pulse parts[3];
            int count=overlap_split(&p,parts);
            if(count){
                for(int i=0;i<count;i++){
                    p=parts[i];
                    publish();
                }
            }else
#endif
            publish();
            active=0;
        }else accumulate(&p);
    }else if(zc.smooth>=zc.threshold && sc.smooth>=sc.threshold){
        if(!confirm)pending=(Pulse){.start=tick>=lag+2 ? tick-lag-2 : 0};
        accumulate(&pending);
        if(++confirm==2){
            p=pending;
            active=1;
            confirm=0;
        }
    }else{
        confirm=0;
        quiet(&zc);
        quiet(&sc);
    }
#ifdef DSP_TRACE
    fprintf(stderr,"%u,%d,%d,%d,%d,%d,%d,%d\n",tick,zc.base,sc.base,
            zc.smooth,sc.smooth,zc.threshold,sc.threshold,active);
#endif
    tick++;
}
