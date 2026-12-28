#include "dsp.h"
Stats stats;
void record_event(Event e){
 Stats *b=&stats;
 b->total++;
 b->flags|=e.qc;
#ifndef DSP_EXPERIMENT
 // Legacy acquisition has no separate open-gate watchdog.
 if(e.w>=WINDOW_LIMIT*Q/5 && !(e.qc&RECOVERED))b->flags|=CAPTURE_STALLED;
#endif
 track_timing(b,e);
 if(e.qc&(UNRELIABLE|NO_WAVE))return;
 if(e.h<=0 || e.h>=256*Q)return;
 if(e.kind==PAIR){b->pairs[e.h<46*Q]++;return;}
 if(e.kind!=RBC && e.kind!=PLT && e.kind!=GIANT)return;
 int k=e.kind!=RBC;
 b->count[k]++;
 if(e.qc&(COUNT_ONLY|RECOVERED))return;
 b->hist[k][e.h/Q]++;b->sized[k]++;b->sum[k]+=e.h;
 if(!k)b->sq+=(int64_t)e.h*e.h/Q;
}
static unsigned root64(uint64_t x){
 uint64_t r=0;
 for(uint64_t bit=1ULL<<62;bit;bit>>=2){
   if(x>=r+bit){x-=r+bit;r=(r>>1)+bit;}else r>>=1;
 }
 return (unsigned)r;
}
static unsigned corrected(int k){
 // -log(1-p)/p in steps of 0.05, capped at p=0.50
 static const int lut[]={65536,67231,69049,71006,73120,75414,77962,80664,83694,87066,90852};
 unsigned n=stats.count[k]+stats.pairs[k];
 if(!n)return 0;
 unsigned i=(20ULL*stats.pairs[k]+n/2)/n;
 return (unsigned)(((uint64_t)n*lut[i>10?10:i]+Q/2)/Q);
}
void summary(int flags,unsigned depth,unsigned lost){
 Stats *b=&stats;
 flags|=b->flags;
 if(lost)flags|=LOSS;
 // Missing waveform evidence is distinct from queue loss, but reporting
 // only the surviving cells would silently understate the run count.
 if(flags&FATAL_FLAGS){frame("F,%u,%u,%u",(unsigned)flags,depth,lost);return;}
 int m=b->sized[0]?b->sum[0]/b->sized[0]:0;
 int v=b->sized[1]?b->sum[1]/b->sized[1]:0;
 int64_t variance=m?b->sq/b->sized[0]*Q-(int64_t)m*m:0;
 int rd=variance>0?100LL*Q*root64(variance)/m:0;
 if(m && m<80*Q)flags|=MICRO;
 if(m>100*Q)flags|=MACRO;
 if(rd>15*Q)flags|=WIDE;
 unsigned pairs=b->pairs[0]+b->pairs[1];
 if(100ULL*pairs>LOSS_PERCENT*(uint64_t)b->total)flags|=DILUTE;
 frame("S,%u,%u,%u,%u,%u,%u,%u,%u,%d,%d,%d\n",(unsigned)flags,depth,lost,b->total,pairs,b->count[0],b->count[1],corrected(0),m,rd,v);
 frame("P,%u\n",corrected(1));
 for(int k=0;k<2;k++)for(int i=0;i<256;i++)if(b->hist[k][i])frame("H,%d,%d,%u\n",k,i,b->hist[k][i]);
#ifdef HP_RELEASE
 frame("T,%u,%u",b->sized[0],b->sized[1]);
#endif
}
