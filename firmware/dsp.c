#include "dsp.h"
Event features(Pulse p){
#ifdef DSP_EXPERIMENT
 int area=area_q16(p.sum);
#else
 int area=sat((int64_t)p.sum/(5*GAIN));
#endif
 Event e={p.start,volume(p.h),volume(p.s),area,
          p.n*Q/5,volume(p.rise),UNKNOWN,25,p.qc};
 return e;
}

