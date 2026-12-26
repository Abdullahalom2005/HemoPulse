// Deterministic producer/consumer interleaving with a delayed reader.
#include "overlap.h"
#include <assert.h>
static void pair(unsigned start){
    for(int i=0;i<30;i++){
        int a=8-abs(i-7),b=8-abs(i-21);
        if(a<0)a=0;
        if(b<0)b=0;
        overlap_sample(i,(a+b)*80*Q,(a*50+b*90)*Q);
    }
    overlap_seal(start);
}
int main(void){
    Pulse old={.start=20,.n=30},next={.start=80,.n=30},parts[3];
    overlap_sample(0,Q,Q);
    overlap_cancel();
    for(int i=0;i<WAVE_SLOTS;i++)pair(old.start+i);
    for(int i=0;i<30;i++)overlap_sample(i,0,0);
    overlap_seal(next.start);
    assert(overlap_skipped()==1);
    assert(!overlap_split(&next,parts));
    assert(overlap_split(&old,parts)==2);
    assert(parts[0].h==640*Q && parts[1].h==640*Q);
    assert(!overlap_split(&old,parts));
    for(int i=1;i<WAVE_SLOTS;i++){
        old.start++;
        assert(overlap_split(&old,parts)==2);
    }
    pair(next.start);
    assert(overlap_split(&next,parts)==2);
    return 0;
}
