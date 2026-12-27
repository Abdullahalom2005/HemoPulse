#pragma once
#include "acquisition.h"
#include "overlap.h"

// One FIFO consumer. No I/O, blocking, or reconstruction search here.
// Return 0 for an empty queue or 1-3 events for one captured window.
static inline int classify_next(Event events[3]){
    unsigned index=out;
    if(index==READ(in))return 0;
    Pulse source=ring[index%HP_CAPACITY],parts[3];
    WRITE(out,index+1);
    int n=0;
#ifdef OVERLAP
    if(source.s && !source.qc)n=overlap_split(&source,parts);
#endif
    if(!n)parts[n++]=source;
    for(int i=0;i<n;i++){
        events[i]=decide(parts[i]);
        record_event(events[i]);
    }
    return n;
}
