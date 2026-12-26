#include "dsp.h"
// ADC codes per fL at the nominal gain.
#ifdef DSP_EXPERIMENT
static int gain_q16=GAIN*Q;
#ifdef DSP_FAST
// Scale factors are prepared only at setup. Truncated reciprocals
// underestimate the quotient, so corrections always round upward.
static uint32_t peak_inv=(1ULL<<48)/(GAIN*Q);
static uint32_t area_inv=(1ULL<<51)/(5*GAIN*Q);
#endif

// Set once before capture using five independent, baseline-subtracted
// reference peak readings in ADC codes. Reject invalid input atomically.
int calibrate(const int peaks[5], int reference_fl){
    if(!peaks || reference_fl<1 || reference_fl>255)return 0;
    int sorted[5];
    for(int i=0;i<5;i++){
        if(peaks[i]<=0 || peaks[i]>=4095)return 0;
        int j=i;
        while(j && sorted[j-1]>peaks[i]){
            sorted[j]=sorted[j-1];
            --j;
        }
        sorted[j]=peaks[i];
    }
    int gain=sorted[2]*Q/reference_fl;
    if(gain<8*Q || gain>24*Q)return 0;
    gain_q16=gain;
#ifdef DSP_FAST
    peak_inv=(uint32_t)((1ULL<<48)/gain);
    area_inv=(uint32_t)((1ULL<<51)/(5*gain));
#endif
    return 1;
}

int volume(int peak){
#ifdef DSP_FAST
    unsigned x=peak<0?0u-(unsigned)peak:(unsigned)peak;
    // Error < x/2^32, at most one unit. The remainder is below
    // twice the divisor, so the low 32 bits suffice even on wrap.
    unsigned v=(uint64_t)x*peak_inv>>32;
    v+=((x<<16)-v*(unsigned)gain_q16 >= (unsigned)gain_q16);
    if(peak<0)return -(int)v;
#else
    int v=(int)((int64_t)peak*Q/gain_q16);
#endif
    // The existing histograms have 256 bins. Clamp before indexing.
    return v<256*Q ? v : 256*Q-1;
}
int area_q16(int64_t sum){
#ifdef DSP_FAST
    // AUC sums nonnegative samples. Removing four low bits bounds
    // the product even at saturation. Error < 15/40 + 120/16 = 7.875
    // over the saturation range, < 1 for a 96-sample ADC window.
    if(sum<=0)return 0;
    uint32_t d=5*gain_q16;
    uint64_t x=sum;
    if(x>=((uint64_t)INT_MAX*d+Q-1)>>16)return INT_MAX;
    uint32_t q=((x>>4)*area_inv)>>31;
    uint64_t rem=(x<<16)-(uint64_t)q*d;
    while(rem>=d){rem-=d;q++;}
    return (int)q;
#else
    return sat(sum*Q/(5*gain_q16));
#endif
}
#else
int volume(int peak){return peak/GAIN;}
#endif

