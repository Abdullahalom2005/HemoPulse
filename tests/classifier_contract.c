// Contract tests for the DSP to classifier handoff. No ADC generator required.
#include "dsp.h"
#include "classifier_thresholds.h"
#include "acquisition.h"
#include "overlap.h"
#include <assert.h>
static Pulse pulse(int fl,int n){
    int h=fl*GAIN*Q;
    return (Pulse){.n=n,.h=h,.s=h*2/3,.sum=(int64_t)h*n/2};
}
static void delayed_reader(int interval){
    // Three batches with 16, 16 and 17 pulses. Hold the consumer until
    // the selected service interval.
    for(int block=0;block<3;block++){
        for(int i=0;i<4096;i++){
            int high=i%240>=40 && i%240<60 && i/240<16+(block==2);
            capture((Sample){512+1440*high,512+960*high});
            if((i+1)%interval)continue;
            while(out!=in){
                Pulse source=ring[out%HP_CAPACITY],parts[3];
                WRITE(out,out+1);
                if(!source.qc)assert(!overlap_split(&source,parts));
                Event e=decide(source);
                if(source.qc&NO_WAVE)assert(e.kind==UNKNOWN && e.confidence==0);
                record_event(e);
            }
        }
    }
    unsigned expected=interval==4096?49-3*WAVE_SLOTS:0;
    assert(!lost && overlap_skipped()==expected && stats.total==49);
    assert(stats.count[0]==49-expected && stats.sized[0]==49-expected);
    assert(!!(stats.flags&NO_WAVE)==!!expected);
    summary(0,peak,lost);
    stats=(Stats){0};
}
int main(int argc,char **argv){

    if(argc==2){delayed_reader(argv[1][0]=='d'?4096:atoi(argv[1]));return 0;}
    assert(sizeof(Pulse)==32 && sizeof(Event)==32);
    Pulse p=pulse(90,21);
    p.rise=p.h/3;
    assert(decide(p).kind==RBC);
    p.n=22;
    assert(decide(p).kind==AXIS);
    p=pulse(90,31);
    p.sum=(int64_t)p.h*24;
    assert(decide(p).kind==RBC);
    p.n=32;
    assert(decide(p).kind==PAIR);
    p.sum=(int64_t)p.h*23;
    assert(decide(p).kind==RBC);
    p=pulse(30,20);
    p.s=30*GAIN*FRAGMENT_RATIO_Q16;
    assert(decide(p).kind==UNKNOWN);
    p.s-=GAIN;
    assert(decide(p).kind==FRAGMENT);
    p.s=30*GAIN*GIANT_RATIO_Q16;
    assert(decide(p).kind==UNKNOWN);
    p.s+=GAIN;
    assert(decide(p).kind==GIANT);
    assert(decide(pulse(21,20)).kind==PLT);
    assert(decide(pulse(46,20)).kind==RBC);
    assert(decide(pulse(90,96)).confidence==0);
    p=pulse(90,20);
    assert(qualify(decide(p),59).kind==UNKNOWN);
    assert(qualify(decide(p),60).confidence==60);
    p.qc=NO_WAVE;
    assert(decide(p).kind==UNKNOWN);
    record_event(decide(p));
    assert(!stats.count[0] && (stats.flags&NO_WAVE));
    p=pulse(48,20);
    p.qc=RECOVERED;
    assert(decide(p).kind==UNKNOWN);
    stats=(Stats){0};
    record_event(decide(pulse(80,20)));
    record_event(decide(pulse(100,20)));
    record_event(decide(pulse(10,20)));
    p=pulse(115,20);
    p.qc=RECOVERED;
    record_event(decide(p));
    assert(stats.count[0]==3 && stats.sized[0]==2 && !stats.hist[0][115]);
    assert(stats.sum[0]==180LL*Q && stats.sum[1]==10LL*Q);
    p=pulse(90,40);
    p.sum=(int64_t)p.h*30;
    record_event(decide(p));
    assert(stats.pairs[0]==1 && stats.count[0]==3 && !stats.hist[0][90]);
    summary(0,0,0);
    return 0;
}
