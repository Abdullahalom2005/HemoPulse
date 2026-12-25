#include "acquisition.h"
unsigned tick,fault;
Pulse p;
int active;
static int bz=512*Q,bs=512*Q,prevz,prevs,stuckz,stucks;
static Sample last;
void capture(Sample x){
 /* The replay stops at this pair. Leave the filter history untouched. */
 if(x.z>4095 || x.s>4095){
   if(x.z>4095)fault|=ZFAIL;
   if(x.s>4095)fault|=SFAIL;
   return;
 }
 monitor(x,bz,bs,&fault);
 stuckz=x.z==last.z?stuckz+1:0;
 stucks=x.s==last.s?stucks+1:0;
 if(stuckz>=5000)fault|=ZFAIL;
 if(stucks>=5000)fault|=SFAIL;
 last=x;
 int dz=x.z*Q-bz,ds=x.s*Q-bs;
 int z=(dz+prevz)>>1,s=(ds+prevs)>>1;
 prevz=dz;prevs=ds;
 if(!active && (z>=10*Q||s>=12*Q)){p=(Pulse){.start=tick};active=1;}
 if(!active){bz+=dz>>7;bs+=ds>>7;}
 else if(z<=4*Q && s<=5*Q){publish();active=0;}
 else if(p.n<96){
   p.n++;if(z>0)p.sum+=z;
   if(s>p.s)p.s=s;
   if(z-p.valley>p.rise && p.valley<p.h)p.rise=z-p.valley;
   if(z>=p.h)p.valley=p.h=z;
   else if(z<p.valley)p.valley=z;
 }
 tick++;
}

