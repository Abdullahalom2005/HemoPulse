#include "dsp.h"
#include "classifier_thresholds.h"

// Confidence is a rule score, not a calibrated probability. An AXIS label
// is useful for diagnostics even when its measurement fails the quality gate.
Event qualify(Event e,int sqi){
    if(sqi<MIN_SQI || (e.qc&(NO_WAVE|UNRELIABLE))){
        e.qc=(e.qc&~COUNT_ONLY)|UNRELIABLE;
        if(e.kind!=AXIS)e.kind=UNKNOWN;
        e.confidence=0;
    }else if(e.confidence>sqi)e.confidence=sqi;
    return e;
}

Event decide(Pulse p){
    Event e=features(p);
    if(p.n<MIN_WIDTH || p.n>=WINDOW_LIMIT || p.h<=0 || p.s<=0 ||
       e.h>=256*Q-1 || e.s>=256*Q-1 || (p.qc&(NO_WAVE|UNRELIABLE)))
        return qualify(e,0);
#ifdef SUBMISSION
    // Short, near-floor excursions lack enough support for a platelet
    // when the optical peak is also weaker than the impedance peak.
    if((p.n<=7 && e.h<3*Q && e.s<e.h) || (e.h<3*Q/2 && e.s<3*Q/2))
        return qualify(e,0);
#endif
    // Preserve the detector gate for both width and indexing. A complex
    // shape takes precedence over the volume thresholds.
    if(p.n>=AXIS_WIDTH && e.r>e.h/4){
        e.kind=AXIS;e.confidence=90;
#ifdef HP_RELEASE
    // The area rule alone calls every long rectangle a coincidence.
    // Retain a near-floor platelet with strong scatter, low rebound and
    // at least 80% fill. Split candidates have already had a valley test.
    }else if(p.n>=PAIR_WIDTH && e.h>=Q && e.h<3*Q && e.s>e.h &&
             e.r<=e.h/8 && (int64_t)e.a*25>=4LL*e.h*p.n){
        e.kind=PLT;e.confidence=70;
#endif
    }else if(p.n>=PAIR_WIDTH && (int64_t)e.a*10>(int64_t)e.h*46){
        e.kind=PAIR;e.confidence=88;
    }else if(e.h>=46*Q){
        e.kind=RBC;e.confidence=98;
    }else if(e.h>=22*Q){
        int64_t scatter=(int64_t)e.s*Q;
        if(scatter>(int64_t)e.h*GIANT_RATIO_Q16){
            e.kind=GIANT;e.confidence=85;
        }else if(scatter<(int64_t)e.h*FRAGMENT_RATIO_Q16){
            e.kind=FRAGMENT;e.confidence=85;
        }
    }else if(e.h>=Q){
        e.kind=PLT;e.confidence=96;
    }
    if(p.qc&RECOVERED){
        // Subtract the maximum accepted step on either channel. Only a
        // clear, uncomplicated RBC can survive. Never size this event.
        if(e.kind!=RBC || p.h<=64*Q || volume(p.h-64*Q)<46*Q ||
           p.s<=64*Q || 4LL*(p.s-64*Q)<p.h || p.s>2LL*(p.h-64*Q) ||
           p.rise>p.h/4 || p.n>=PAIR_WIDTH)return qualify(e,0);
        e.qc|=COUNT_ONLY;
        e.confidence=50;
    }
    return e;
}
