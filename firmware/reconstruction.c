#include "reconstruction.h"
#include "overlap.h"
#include "templates.h"

// Host-only search. Template weights are unsigned fractions of 256.
// Project both ADC channels onto a shared pair of shapes, fitting four
// amplitudes independently. Dot products use bounded 64-bit intermediates.
typedef struct {int cost, index, offset, gap, h[2], optical[2];} Fit;

static int weight(const int *v,int t){
    return (unsigned)t<32?v[t]:0;
}

static int amplitude(int64_t num,int64_t den){
    if(num<=0 || num>den*16)return 0;
    // First scale to ADC codes, then retain fractional precision via remainder.
    num*=256;
    return (int)((num/den)*Q+(num%den)*Q/den);
}

static int fit_pair(Pulse p,Pulse out[3]){
    if(p.n<10 || p.n>56 || p.h<25*Q)return 0;
    int single=INT_MAX;
    Fit best={.cost=INT_MAX};
    const int *z=window_samples(0),*s=window_samples(1);
    for(int m=0;m<(int)(sizeof templates/sizeof templates[0]);m++){
        int width=16+2*(m/3);
        const int *v=templates[m];
        for(int off=-7;off<=0;off++){
            for(int gap=0;gap<width;gap++){
                if(gap && gap<4)continue;
                int tail=off+width+gap;
                if(tail>p.n+4 || tail<p.n-9)continue;
                int64_t aa=0,bb=0,ab=0,az=0,bz=0,as=0,bs=0;
                for(int i=0;i<p.n;i++){
                    int a=weight(v,i-off), b=gap?weight(v,i-off-gap):0;
                    int u=(z[i]+Q/2)/Q,w=(s[i]+Q/2)/Q;
                    aa+=a*a; bb+=b*b; ab+=a*b;
                    az+=a*u; bz+=b*u; as+=a*w; bs+=b*w;
                }
                if(!gap)bb=1;
                int64_t den=aa*bb-ab*ab;
                if(den<=0 || den<aa*bb/12)continue;
                Fit f={.index=m,.offset=off,.gap=gap};
                f.h[0]=amplitude(az*bb-bz*ab,den);
                f.optical[0]=amplitude(as*bb-bs*ab,den);
                f.h[1]=amplitude(bz*aa-az*ab,den);
                f.optical[1]=amplitude(bs*aa-as*ab,den);
                if(gap && (f.h[0]<24*Q || f.h[1]<24*Q ||
                           f.optical[0]<16*Q || f.optical[1]<16*Q))continue;
                for(int i=0;i<p.n;i++){
                    int a=weight(v,i-off),b=weight(v,i-off-gap);
                    int dz=(int)((z[i]-((int64_t)a*f.h[0]+(int64_t)b*f.h[1])/256)/Q);
                    int ds=(int)((s[i]-((int64_t)a*f.optical[0]+(int64_t)b*f.optical[1])/256)/Q);
                    f.cost=sat((int64_t)f.cost+dz*dz+ds*ds);
                    if(f.cost>(gap?best.cost:single))break;
                }
                if(!gap && f.cost<single)single=f.cost;
                if(gap && f.cost<best.cost)best=f;
            }
        }
    }
    // Reject weak improvements, extrapolated peaks and poorly fitting shapes.
    if(best.cost>p.n*160 || best.cost*3>=single || single-best.cost<400)return 0;
    // A broad single peak can fit a sum of two narrower templates. Without
    // a clear rebound require independent evidence from the optical ratio.
    int64_t x=(int64_t)best.h[0]*best.optical[1], y=(int64_t)best.h[1]*best.optical[0];
    if(p.rise<p.h/8 && 50*(x>y?x-y:y-x)<=(x>y?x:y))return 0;
    // A small residual on a large cell can just be template mismatch.
    // Require a distinct scatter signature before reporting a weak satellite.
    int weak=best.h[0]<best.h[1]?0:1;
    if(4LL*best.h[weak]<best.h[1-weak] &&
       (best.optical[weak]<=best.h[weak] ||
        4LL*best.optical[1-weak]>=3LL*best.h[1-weak]))return 0;
    int width=16+2*(best.index/3);
    int64_t area=0;
    for(int i=0;i<width;i++)area+=templates[best.index][i];
    for(int j=0;j<2;j++){
        int offset=best.offset+j*best.gap;
        if(offset+width/3<0 || offset+width/2>=p.n)return 0;
        out[j]=(Pulse){.start=p.start+j*best.gap,.h=best.h[j],.s=best.optical[j],
                       .n=width,.sum=area*best.h[j]/256};
    }
    return 2;
}

int reconstruct(Pulse p,Pulse out[3],int *method){
    int n=overlap_split(&p,out);
    if(n){*method=VALLEY_SPLIT;return n;}
    // Test a second shape only when the valley test left one window.
    if(fit_pair(p,out)){
        *method=TEMPLATE_FIT;
        return 2;
    }
    *method=SINGLE;
    out[0]=p;
    return 1;
}

Quality quality(Pulse p,int noise,unsigned flags,int incomplete,int method){
    Quality q={100,0};
    int floor=noise>Q?noise:Q;
    int weak=p.h<p.s?p.h:p.s;
    if(weak<4LL*floor){q.score-=60;q.reasons|=LOW_SIGNAL;}
    else if(weak<7LL*floor){q.score-=20;q.reasons|=LOW_SIGNAL;}
    if(p.h>4LL*p.s || p.s>3LL*p.h){q.score-=65;q.reasons|=IMBALANCE;}
    if(incomplete || p.n>=96){q.score=0;q.reasons|=TRUNCATED;}
    if(flags&(ZFAIL|SFAIL)){q.score=0;q.reasons|=BAD_ADC;}
    if(flags&(ZDRIFT|SDRIFT)){q.score-=15;q.reasons|=BASELINE_SHIFT;}
    if(p.n<4){q.score=0;q.reasons|=BAD_WIDTH;}
    if(volume(p.h)>=256*Q-1 || volume(p.s)>=256*Q-1){q.score=0;q.reasons|=CLIPPED;}
    if(method==SINGLE && p.rise>p.h/4 && p.n>=22){
        q.score-=55;q.reasons|=AMBIGUOUS;
    }
    if(q.score<0)q.score=0;
    return q;
}
