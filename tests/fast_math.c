#include "dsp.h"
#include <assert.h>

static unsigned seed=7513,checks;
static unsigned draw(void){
    seed=1664525u*seed+1013904223u;
    return seed;
}
static void verify(int gain,int peak,int64_t sum){
    int v=(int)((int64_t)peak*Q/gain);
    if(v>=256*Q)v=256*Q-1;
    assert(volume(peak)==v);
    assert(area_q16(sum)==sat(sum*Q/(5*gain)));
    checks++;
}
int main(void){
    verify(GAIN*Q,INT_MIN,0);
    unsigned gains=0;
    for(int fl=1;fl<=255;fl++){
        for(int adc=8*fl;adc<=24*fl && adc<4095;adc++){
            int p[5]={adc,adc,adc,adc,adc};
            assert(calibrate(p,fl));
            int gain=adc*Q/fl;
            gains++;
            int64_t cap=((int64_t)INT_MAX*5*gain+Q-1)>>16;
            for(int j=-1;j<=1;j++){
                verify(gain,256*gain+j,cap+j);
                verify(gain,46*gain+j,96LL*4095*Q+j);
                verify(gain,22*gain+j,5LL*gain+j);
            }
            verify(gain,INT_MAX,1);
            for(int j=0;j<4;j++){
                unsigned x=draw();
                verify(gain,x>>1,((uint64_t)(draw()%6)<<32)+draw());
                verify(gain,-(int)(x>>1),((uint64_t)(draw()%64)<<32)+draw());
            }
        }
    }
    printf("%u gain inputs, %u exact volume and area checks\n",gains,checks);
}
