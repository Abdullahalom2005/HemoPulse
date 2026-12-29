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
static unsigned tick, confirm, wrapped;
// Timestamps stay modulo 2^32. Only the true beginning has empty history.
static unsigned backdate(unsigned t,unsigned delay){
    return wrapped || t>=delay ? t-delay : 0;
}
static int shape_peak;
static unsigned lag;
static uint16_t history[16];
static int manual;
#ifdef AUTO_SYNC
static unsigned target_lag;
// Replay consumer runs this after capture of a block, never inside capture().
void service_sync(const Sample *block,unsigned count){
    if(!manual)target_lag=sync_block(block,count,zc.base/Q,sc.base/Q);
}
#endif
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
    if(tick || wrapped || samples>10)return 0;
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

#ifdef DSP_FAST
// The median is already in the delay line. Peak limiting is only
// needed by pulse accumulation, never by the quiet baseline update.
static inline void limit_peak(Channel *c){
    int residual=c->history[tick&3];
    int centre=c->older*Q-c->base;
    int margin=4*c->noise+4*Q+(residual>0?residual/4:0);
    c->peak_sample=centre>residual+margin?residual:centre;
}
static inline __attribute__((always_inline))
#else
static
#endif
void filter(Channel *c, int raw, unsigned bit){
    // The initial 512 is a filter seed, not a physical ADC transition.
    if(raw!=c->prev || (!tick && !wrapped))c->unchanged=0;
    else if(c->unchanged<5000)c->unchanged++;
    if(c->unchanged>=5000)fault|=bit;

    // A local maximum with two much smaller neighbours is a possible impulse.
    // Use the median for triggering and a bounded centre sample for height.
    int m=median(c->older,c->prev,raw);
    int residual=m*Q-c->base;
#ifndef DSP_FAST
    int centre=c->prev*Q-c->base;
    int margin=4*c->noise+4*Q+(residual>0 ? residual/4 : 0);
    c->peak_sample=centre>residual+margin ? residual : centre;
#endif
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

static unsigned peak_tick,overrun;
static void accumulate(Pulse *q){
    if(q->n>=WINDOW_LIMIT){
        // Count samples beyond storage independently of alignment delay.
        // Once 160 samples have accumulated the blind interval is permanent.
        if(overrun<160-WINDOW_LIMIT && ++overrun==160-WINDOW_LIMIT)fault|=CAPTURE_STALLED|UNRELIABLE;
        return;
    }
#ifdef DSP_FAST
    limit_peak(&zc);
    limit_peak(&sc);
#endif
    int z=zc.peak_sample;
#ifdef OVERLAP
    overlap_sample(q->n,z,sc.peak_sample);
#endif
    q->n++;
    if(q->n==WINDOW_LIMIT){
        // An EOF flush of this still-open window must fail closed.
        overrun=0;
        q->qc|=CAPTURE_STALLED|UNRELIABLE;
    }
    if(z>0)q->sum+=z;
    if(sc.peak_sample>q->s)q->s=sc.peak_sample;
    if(z>q->h){q->h=z;peak_tick=tick;}
    // Shape uses the quieter envelope. A noisy sample is not a second peak.
    int y=zc.smooth;
    if(q->n==1)shape_peak=q->valley=y;
    if(q->valley<shape_peak && y-q->valley>q->rise)q->rise=y-q->valley;
    if(y>=shape_peak)q->valley=shape_peak=y;
    else if(y<q->valley)q->valley=y;
}

// Retain impedance-only evidence while waiting for a delayed scatter pulse.
// Never invent a scatter value. Missing optical evidence stays unclassified.
static Pulse orphan;
static unsigned wait_s,missing;
static void impedance_only(void){
    if(sc.smooth>=sc.threshold){
        orphan.n=wait_s=0;
        return;
    }
    if(zc.smooth>=zc.threshold && !wait_s){
        if(!orphan.n)orphan=(Pulse){.start=backdate(tick,lag+2)};
        if(orphan.n<WINDOW_LIMIT){
#ifdef DSP_FAST
            limit_peak(&zc);
#endif
            orphan.n++;
            if(zc.peak_sample>orphan.h)orphan.h=zc.peak_sample;
            if(zc.peak_sample>0)orphan.sum+=zc.peak_sample;
        }
    }else if(orphan.n && ++wait_s>10){
        if(orphan.n>=4 && orphan.n<WINDOW_LIMIT && orphan.h>=16*Q &&
           orphan.h>=5*zc.noise){
            if(++missing>=3)fault|=SFAIL;
            p=orphan;
            publish();
        }
        orphan.n=wait_s=0;
    }
}

// Save the pulse at the first stable tail sample, before the confirmation
// interval inflates its area and duration. Rebase only shifted channels.
static unsigned plateau;
static int level_z,level_s,shifted;
static int low_z,high_z,low_s,high_s,total_z,total_s;
static Pulse before_step;
static int baseline_step(void){
    int z=zc.smooth,s=sc.smooth;
    // Decide which channel shifted from a full plateau. With +/-8 codes
    // of noise the quiet channel can cross the old mask on individual samples.
#ifdef SUBMISSION
    const int limit=256*Q;
#else
    const int limit=128*Q;
#endif
    if(z< -10*Q || s< -10*Q || z>limit || s>limit){
        plateau=0;
        return 0;
    }
    if(!plateau || z-low_z>18*Q || high_z-z>18*Q ||
       s-low_s>18*Q || high_s-s>18*Q){
        plateau=1;
        before_step=p;
        total_z=low_z=high_z=z;
        total_s=low_s=high_s=s;
        return 0;
    }
    if(z<low_z)low_z=z;
    if(z>high_z)high_z=z;
    if(s<low_s)low_s=s;
    if(s>high_s)high_s=s;
    // 112 * 256 * Q fits in signed 32 bits.
    total_z+=z;
    total_s+=s;
    // A shared plateau can still be a weak flat pulse. Give the falling
    // edge priority through the supported window. A quiet opposite channel
    // still permits the short asymmetric recovery path.
    plateau++;
    if(plateau!=40 && plateau!=112)return 0;
#ifdef HP_RELEASE
    if(plateau==40 && total_z>=40*5*Q && total_s>=40*5*Q)return 0;
#endif
    if(plateau==40 && (total_z>40*64*Q || total_s>40*64*Q))return 0;
    level_z=total_z/(int)plateau;
    level_s=total_s/(int)plateau;
    plateau=0;
    if((level_z>64*Q || level_s>64*Q) && abs(level_z-level_s)>10*Q)return 0;
    int mask=(level_z>=5*Q) | ((level_s>=5*Q)<<1);
    if(!mask || (mask==3 && abs(level_z-level_s)>10*Q))return 0;
    shifted=mask;
    if(mask&1)zc.base+=level_z;
    if(mask&2)sc.base+=level_s;
    zc.sum=sc.sum=zc.smooth=sc.smooth=0;
    for(int i=0;i<4;i++)zc.history[i]=sc.history[i]=0;
    return 1;
}

static void finish_window(void){
#if defined(OVERLAP) && !defined(RECONSTRUCT)
    if(p.s && !p.qc && in-READ(out)<HP_CAPACITY){
        if(!overlap_seal(p.start))p.qc|=NO_WAVE;
    }
    else overlap_cancel();
#endif
    publish();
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
    if(target_lag!=lag && !manual){
        // Only change the delay line between pulses. Keep history even at zero lag.
        if(!active && !confirm && abs(zc.smooth)<zc.threshold &&
           abs(sc.smooth)<sc.threshold && abs(x.z*Q-zc.base)<zc.threshold)
            lag=target_lag;
    }
#endif
#if defined(DSP_FAST) && !defined(AUTO_SYNC)
    // Without the tracker the delay is fixed before the first pair.
    if(lag)
#endif
        history[tick&15]=x.z;
    if(lag){
        x.z=!wrapped && tick<lag ? 512 : history[(tick-lag)&15];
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
            // A confirmed falling edge resolves the provisional stall only.
            // Its truncated features remain unreliable. Sticky faults survive.
            p.qc&=~CAPTURE_STALLED;
            finish_window();
            active=0;
        }else if(baseline_step()){
            // For a single offset the other channel confirms the pulse end.
            // Without that evidence report a truncated window near the peak.
            if(shifted!=3 && before_step.n>=4 && before_step.n<WINDOW_LIMIT &&
               before_step.h-level_z>=16*Q && before_step.s-level_s>=12*Q){
                p=before_step;
                p.qc|=RECOVERED;
                finish_window();
            }else if(p.h-level_z>=16*Q && p.s-level_s>=12*Q){
                p.start=backdate(peak_tick,lag+1);
                p.n=WINDOW_LIMIT;
                p.qc=RECOVERED|UNRELIABLE;
                finish_window();
            }
#if defined(OVERLAP) && !defined(RECONSTRUCT)
            else overlap_cancel();
#endif
            active=0;
        }else{
            accumulate(&p);
        }
    }else if(zc.smooth>=zc.threshold && sc.smooth>=sc.threshold){
        orphan.n=wait_s=0;
        if(!confirm)pending=(Pulse){.start=backdate(tick,lag+2)};
        accumulate(&pending);
        if(++confirm==2){
            plateau=missing=0;
            p=pending;
            active=1;
            confirm=0;
        }
    }else{
#if defined(OVERLAP) && !defined(RECONSTRUCT)
        if(confirm)overlap_cancel();
#endif
        if(orphan.n || zc.smooth>=zc.threshold)impedance_only();
        confirm=0;
        quiet(&zc);
        quiet(&sc);
    }
#ifdef DSP_TRACE
    fprintf(stderr,"%u,%d,%d,%d,%d,%d,%d,%d\n",tick,zc.base,sc.base,
            zc.smooth,sc.smooth,zc.threshold,sc.threshold,active);
#endif
    if(++tick==0)wrapped=1;
}
