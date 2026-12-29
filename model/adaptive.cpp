// Discrete-event model of the adaptive schedule. Shared C numerical kernels.
// No RTOS, DMA driver, task notifications or firmware pipeline wrapper.
extern "C" {
#include "acquisition.h"
#include "channel_sync.h"
#include "overlap.h"
#include "replay_setup.h"
}
#include <algorithm>
#include <array>
#include <fstream>
#include <iostream>

struct Replay {
    unsigned long long pairs=0, windows=0, blocks=0;
    void drain(){
        while(out!=in){
            Pulse pulse=ring[out++ % HP_CAPACITY], parts[3]={};
            ++windows;
            int n=pulse.s && !pulse.qc ? overlap_split(&pulse,parts) : 0;
            if(!n)parts[n++]=pulse;
            for(int j=0;j<n;++j){
                Event e=decide(parts[j]);
                record_event(e);
                emit(e);
            }
        }
    }
    void half(const Sample *x,unsigned n){
        for(unsigned i=0;i<n;i+=32){
            unsigned length=std::min(32u,n-i);
            for(unsigned j=0;j<length;++j)capture(x[i+j]);
            service_sync(x+i,length);
            ++blocks;
        }
        pairs+=n;
        drain();
    }
};

int main(int argc,char **argv){
    if(setup_replay(argc,argv))return 2;
    std::ifstream stream(argv[1],std::ios::binary);
    if(!stream)return 2;
    Replay replay;
    std::array<Sample,256> buffer;
    while(stream){
        stream.read(reinterpret_cast<char*>(buffer.data()),sizeof buffer);
        unsigned bytes=stream.gcount(),n=0;
        while(n<bytes/sizeof(Sample) && buffer[n].z<=4095 && buffer[n].s<=4095)++n;
        replay.half(buffer.data(),n);
        if(n*sizeof(Sample)!=bytes){fault|=INPUT_ERROR;break;}
    }
    if(!replay.pairs || active || stream.bad())fault|=INPUT_ERROR;
    summary(fault,peak,lost);
    // Scenario costs, not measured cycles. Excludes UART and context switching.
    std::cerr<<"pairs "<<replay.pairs<<" blocks "<<replay.blocks<<" windows "<<replay.windows
             <<" budget_model "<<316*replay.pairs+1200ULL*stats.total<<"\n";
    return lost || ((fault|stats.flags)&FATAL_FLAGS);
}
