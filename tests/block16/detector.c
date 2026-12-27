/* Experimental input only. Little-endian packed Z (low) and S (high). */
#include "noise.h"
unsigned tick, fault;
int active;
Pulse p;
static int bz=512*Q, bs=512*Q, prevz, prevs;
static unsigned stable;
static int noise16;
static int zhist[7],shist[7];
static inline int plateau(int z,int s){
    int ok=stable==7 && abs(z-zhist[0])<=64 && abs(s-shist[0])<=64;
    for(int i=0;i<6;i++){
        if(ok && (abs(zhist[i+1]-zhist[0])>64 || abs(shist[i+1]-shist[0])>64))ok=0;
    }
    if(stable<7)stable++;
    for(int i=0;i<6;i++){zhist[i]=zhist[i+1];shist[i]=shist[i+1];}
    zhist[6]=z; shist[6]=s;
    return ok;
}
// Fixed 512-pair epochs. Count downward excursions independently of gate activity.
// A second route catches repeated triggers when quiet-block learning starves.
static unsigned broad,starts,learned;
static inline void watchdog(int dz,int ds){
    if((tick&511u)==0)broad=starts=learned=0;
    if((dz>18*Q || ds>18*Q) && ++broad>=10)fault|=HIGH_NOISE;
}
static int tz=10*Q,ts=12*Q;
static inline void learn(int zsum,int ssum,int zl,int sl){
    // Use only negative excursions in balanced, low-amplitude background blocks.
    int z=(bz+Q/2)>>16,s=(bs+Q/2)>>16;
    if(abs(zsum-16*z)>96 || abs(ssum-16*s)>96 || zl>z || sl>s)return;
    int target=(z-zl+s-sl)*16;
    if(target>noise16)noise16=target;
    else noise16+=((target-noise16+4)>>3);
    int t=(noise16+8)/16-3;
    if(t>20)t=20;
    tz=(t>10?t:10)*Q;
    ts=(t>12?t:12)*Q;
    learned=1;
}
typedef struct { unsigned last, repeats; } Run;
static Run rz,rs;
typedef struct { unsigned lo,hi,sum,bits; } Scan;
_Static_assert(sizeof(Sample)==4 && sizeof(unsigned)==4, "32-bit pairs required");

#ifdef PACKED_ARM
#if !defined(__ARM_FEATURE_DSP) || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error Requires a little-endian ARM DSP target
#endif
static inline unsigned lower(unsigned a,unsigned b){
    unsigned r;
    __asm__("usub16 %0,%1,%2\n\tsel %0,%2,%1"
            : "=&r"(r) : "r"(a),"r"(b) : "cc");
    return r;
}
static inline unsigned upper(unsigned a,unsigned b){
    unsigned r;
    __asm__("usub16 %0,%1,%2\n\tsel %0,%1,%2"
            : "=&r"(r) : "r"(a),"r"(b) : "cc");
    return r;
}
static inline unsigned add(unsigned a,unsigned b){
    unsigned r;
    __asm__("uadd16 %0,%1,%2" : "=r"(r) : "r"(a),"r"(b) : "cc");
    return r;
}
#else
static inline unsigned lower(unsigned a,unsigned b){
    return ((uint16_t)a<(uint16_t)b?(uint16_t)a:(uint16_t)b) |
           ((a>>16)<(b>>16)?a&0xffff0000u:b&0xffff0000u);
}
static inline unsigned upper(unsigned a,unsigned b){return (a^b)^lower(a,b);}
static inline unsigned add(unsigned a,unsigned b){
    return ((a+b)&65535u)|(((a&0xffff0000u)+(b&0xffff0000u))&0xffff0000u);
}
#endif
static inline Scan scan(const Sample *x,unsigned n){
    Scan a={~0u,0,0,0};
    for(unsigned i=0;i<n;i++){
        unsigned w=(unsigned)x[i].z|((unsigned)x[i].s<<16);
        a.lo=lower(a.lo,w); a.hi=upper(a.hi,w);
        a.sum=add(a.sum,w); a.bits|=w;
    }
    return a;
}
static inline unsigned raw(Sample x,int ch){return ch?x.s:x.z;}
/* Preserve the reference's 5000 equal transitions (5001 readings).
   Only a prefix can carry an old run over the threshold. */
static inline void track(Run *r,const Sample *x,unsigned n,int ch,int flat,unsigned bit){
    unsigned first=raw(x[0],ch),last=raw(x[n-1],ch);
    if(flat){
        r->repeats=(r->last==first?r->repeats+n:n-1);
        if(r->repeats>=5000){fault|=bit;r->repeats=5000;}
    }else{
        if(r->last==first && r->repeats+n>=5000){
            unsigned k=1;
            while(k<n && raw(x[k],ch)==first)k++;
            if(r->repeats+k>=5000)fault|=bit;
        }
        unsigned k=n-1;
        while(k && raw(x[k-1],ch)==last)k--;
        r->repeats=n-1-k;
    }
    r->last=last;
}

static inline void sample(Sample x){
    int dz=x.z*Q-bz, ds=x.s*Q-bs;
    int z=(dz+prevz)>>1,s=(ds+prevs)>>1;
    prevz=dz; prevs=ds;
    if(!active && (z>=tz || s>=ts)){
        p=(Pulse){.start=tick};
        active=1;
        if(!learned && ++starts>=12)fault|=HIGH_NOISE;
    }
    if(active){
        if(z<=4*Q && s<=5*Q){publish(); active=0; stable=0;}
        else if(p.n<WINDOW_LIMIT){
            p.n++;
            if(z>0)p.sum+=z;
            if(s>p.s)p.s=s;
            if(p.valley<p.h && z-p.valley>p.rise)p.rise=z-p.valley;
            if(z>=p.h)p.valley=p.h=z;
            else if(z<p.valley)p.valley=z;
        }
    }else{
        bz+=dz>>7; bs+=ds>>7;
    }
    tick++;
}

/* n is 1..16. Track idle samples inside candidate blocks. For a quiet full
   block, add floor((mean_Q16 - baseline)/8). Tail blocks use n/128. */
static void valid(const Sample *x,unsigned n,Scan a){
    unsigned zl=(uint16_t)a.lo,zh=(uint16_t)a.hi,sl=a.lo>>16,sh=a.hi>>16;
    if(n==16)watchdog(bz-(int)zl*Q,bs-(int)sl*Q);
    if(!zl || zh==4095)fault|=ZFAIL;
    if(!sl || sh==4095)fault|=SFAIL;
    if(abs(bz-512*Q)>64*Q)fault|=ZDRIFT;
    if(abs(bs-512*Q)>64*Q)fault|=SDRIFT;
    track(&rz,x,n,0,zl==zh,ZFAIL);
    track(&rs,x,n,1,sl==sh,SFAIL);
    int zm=(int)zh*Q-bz,sm=(int)sh*Q-bs;
    if(!active && n==16 && zm<=22*Q && sm<=22*Q &&
       bz-(int)zl*Q<=22*Q && bs-(int)sl*Q<=22*Q)
        learn((uint16_t)a.sum,a.sum>>16,zl,sl);
    if(!active && zm<tz && sm<ts &&
       prevz+zm<2*tz && prevs+sm<2*ts){
        prevz=x[n-1].z*Q-bz; prevs=x[n-1].s*Q-bs;
        if(n==16){
            bz+=(((int)(uint16_t)a.sum<<12)-bz)>>3;
            bs+=(((int)(a.sum>>16)<<12)-bs)>>3;
        }else{
            bz+=(int)(((int64_t)(uint16_t)a.sum*Q-(int64_t)n*bz)>>7);
            bs+=(int)(((int64_t)(a.sum>>16)*Q-(int64_t)n*bs)>>7);
        }
        tick+=n;
        stable=0;
        return;
    }
#ifndef DISABLE_SKIP
    int lz=(int)zl*Q-bz, ls=(int)sl*Q-bs;
    if(active && p.n>=WINDOW_LIMIT && n==16 &&
       ((lz>5*Q && prevz>5*Q) || (ls>6*Q && prevs>6*Q))){
        prevz=x[n-1].z*Q-bz; prevs=x[n-1].s*Q-bs; tick+=n;
    }else
#endif
    for(unsigned i=0;i<n;i++)sample(x[i]);
    int zs=(uint16_t)a.sum,ss=a.sum>>16;
    if(active && n==16 && zh-zl<=40 && sh-sl<=40 && tick-p.start>=16){
        if(plateau(zs,ss)){
            /* A flat step and a real wide plateau can be indistinguishable.
               Resume tracking, but invalidate the entire count summary. */
            fault|=RECOVERED|CAPTURE_STALLED|UNRELIABLE;
            p.qc|=RECOVERED|UNRELIABLE;
            publish(); /* Preserve the incomplete excursion as UNKNOWN. */
            active=0; stable=0;
            bz=(int)(uint16_t)a.sum<<12; bs=(int)(a.sum>>16)<<12;
            prevz=prevs=0;
        }
    }else stable=0;
}
void block16(const Sample *x,unsigned n){
    Scan a=scan(x,n);
    if(a.bits&0xf000f000u){
        unsigned k=0;
        while(k<n && x[k].z<=4095 && x[k].s<=4095)k++;
        if(k)valid(x,k,scan(x,k));
        if(x[k].z>4095)fault|=ZFAIL;
        if(x[k].s>4095)fault|=SFAIL;
        fault|=INPUT_ERROR;
        return;
    }
    valid(x,n,a);
}
