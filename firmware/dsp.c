#include "dsp.h"
Event features(Pulse p){
 Event e={p.start,volume(p.h),volume(p.s),sat((int64_t)p.sum/(5*GAIN)),
          p.n*Q/5,volume(p.rise),UNKNOWN,25};
 return e;
}

