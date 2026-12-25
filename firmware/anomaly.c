#include "dsp.h"
void monitor(Sample x,int bz,int bs,unsigned *flags){
 if(!x.z||x.z==4095)*flags|=ZFAIL;
 if(!x.s||x.s==4095)*flags|=SFAIL;
 if(abs(bz-512*Q)>64*Q)*flags|=ZDRIFT;
 if(abs(bs-512*Q)>64*Q)*flags|=SDRIFT;
}

