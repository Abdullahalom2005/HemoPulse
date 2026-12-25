#include "dsp.h"
// ADC codes per fL at the nominal gain.
#ifdef DSP_EXPERIMENT
static int gain_q16=GAIN*Q;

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
    return 1;
}

int volume(int peak){
    int v=(int)((int64_t)peak*Q/gain_q16);
    // The existing histograms have 256 bins. Clamp before indexing.
    return v<256*Q ? v : 256*Q-1;
}
int area_q16(int64_t sum){return sat(sum*Q/(5*gain_q16));}
#else
int volume(int peak){return peak/GAIN;}
#endif

