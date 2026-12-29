// Seed the private counter just before wrap without a 17 GB fixture.
#include <assert.h>
#include <limits.h>
#include "pipeline.h"
#include "../firmware/adaptive_dsp.c"

int main(void){
    assert(align_optical(10));
    tick=UINT_MAX-79u;
    for(int i=0;i<220;i++){
        int z=(i>=74 && i<94)||(i>=155 && i<175);
        int s=(i>=84 && i<104)||(i>=165 && i<185);
        capture((Sample){512+1440*z,512+936*s});
    }
    assert(wrapped && !align_optical(0) && !fault && in==2);
    assert(ring[0].start>UINT_MAX-10u);
    assert(ring[1].start-ring[0].start==81u);
    Event events[3];
    assert(classify_next(events)==1 && classify_next(events)==1 && stats.total==2);
}
