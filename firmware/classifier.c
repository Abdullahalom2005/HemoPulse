#include "dsp.h"
Event decide(Pulse p){
 Event e=features(p);
 if(p.n<4||p.n>=96||!p.h||!p.s)return e;
 if(p.n>=22 && e.r>e.h/4){e.kind=AXIS;e.confidence=90;}
 else if(p.n>=32 && (int64_t)e.a*10>(int64_t)e.h*46){
    e.kind=PAIR;e.confidence=88;
 }else if(e.h>=22*Q && e.h<46*Q){
    if(e.s>e.h){e.kind=GIANT;e.confidence=85;}
    if(e.s<e.h*3/4){e.kind=FRAGMENT;e.confidence=85;}
 }else if(e.h>=46*Q){e.kind=RBC;e.confidence=98;}
 else if(e.h>=Q){e.kind=PLT;e.confidence=96;}
 return e;
}

