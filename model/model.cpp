#include "dsp.h"
#include <algorithm>
struct Chain {
 int base[2]={512*Q,512*Q},prev[2]={},same[2]={},last[2]={};
 unsigned flags=0,time=0,depth=0,batch=0;
 Pulse pulse={};
 void flush(){
   if(!pulse.n)return;
   Event e=decide(pulse);
   record_event(e);emit(e);pulse=Pulse{};
   depth=std::max(depth,++batch);
 }
 void step(Sample x){
   monitor(x,base[0],base[1],&flags);
   int raw[]={x.z,x.s},d[2],y[2];
   for(int i=0;i<2;i++){
     same[i]=last[i]==raw[i]?same[i]+1:0;
     if(same[i]>=5000)flags|=1<<i;
     last[i]=raw[i];d[i]=raw[i]*Q-base[i];y[i]=(prev[i]+d[i])>>1;prev[i]=d[i];
   }
   if(!pulse.n && y[0]<10*Q && y[1]<12*Q){
     for(int i=0;i<2;i++)base[i]+=d[i]>>7;
   }else if(y[0]<=4*Q && y[1]<=5*Q)flush();
   else if(pulse.n<96){
     if(!pulse.n)pulse.start=time;
     pulse.n++;pulse.sum+=std::max(0,y[0]);pulse.s=std::max(y[1],pulse.s);
     if(pulse.valley<pulse.h)pulse.rise=std::max(pulse.rise,y[0]-pulse.valley);
     pulse.h=std::max(pulse.h,y[0]);
     pulse.valley=y[0]==pulse.h?pulse.h:std::min(pulse.valley,y[0]);
   }
   if(++time%4096==0)batch=0;
 }
};
int main(int argc,char **argv){
 if(argc!=2||!freopen(argv[1],"rb",stdin))return 2;
 Chain c;Sample x;
 bool saw_pair=false;
 for(;;){
   size_t n=fread(&x,1,sizeof x,stdin);
   if(n!=sizeof x){
     if(n || ferror(stdin) || !feof(stdin) || !saw_pair || c.pulse.n)
       c.flags|=INPUT_ERROR;
     break;
   }
   if(x.z>4095 || x.s>4095){
     if(x.z>4095)c.flags|=ZFAIL;
     if(x.s>4095)c.flags|=SFAIL;
     c.flags|=INPUT_ERROR;
     break;
   }
   saw_pair=true;
   c.step(x);
 }
 summary(c.flags,c.depth,0);
 fprintf(stderr,"estimated cycles %llu\n",48ULL*c.time+1400ULL*stats.total);
 return ((c.flags|stats.flags)&(INPUT_ERROR|CAPTURE_STALLED|NO_WAVE))?1:0;
}
