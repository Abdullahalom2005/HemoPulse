// Synchronous host driver. Keep the immediate path as the comparison control.
#ifdef AUTO_SYNC
#include "pipeline.h"
#include "channel_sync.h"

static void consume(void){
    Event events[3];
    int count;
    while((count=classify_next(events))!=0)
        for(int i=0;i<count;i++)emit(events[i]);
}

static int replay_main(int argc,char **argv){
    (void)argc;
    FILE *f=fopen(argv[1],"rb");
    if(!f)return 2;
    Sample buf[32];
#ifdef BATCH_REPLAY
    unsigned pending=0;
#endif
    size_t bytes;
#ifdef HP_RELEASE
    int empty=1;
#endif
    while((bytes=fread(buf,1,sizeof buf,f))){
#ifdef HP_RELEASE
        empty=0;
#endif
        if(bytes%sizeof(Sample))fault|=INPUT_ERROR;
        unsigned n=bytes/sizeof(Sample),i=0;
        while(i<n){
            if(buf[i].z>4095 || buf[i].s>4095){
                n=i;
                bytes=0;
                fault|=INPUT_ERROR;
                break;
            }
            capture(buf[i++]);
#ifndef BATCH_REPLAY
            if(in!=out)consume();
#endif
        }
        if(n)service_sync(buf,n);
#ifdef BATCH_REPLAY
        pending+=n;
        if(pending==256){consume();pending=0;}
#endif
        if(!bytes)break;
    }
    consume(); // drain completed pulses in the final partial block
    int read_failed=ferror(f),error=read_failed;
    fclose(f);
    if(active){
#ifdef OVERLAP
        overlap_cancel();
#endif
        fault|=INPUT_ERROR;
#ifndef BATCH_REPLAY
        // Keep diagnostics for research without accepting incomplete events.
        p.qc|=UNRELIABLE;
        publish();
        consume();
#endif
    }
#ifdef HP_RELEASE
    if(empty)fault|=INPUT_ERROR;
    if((fault|stats.flags)&FATAL_FLAGS)error=1;
#endif
    if(read_failed)fault|=INPUT_ERROR;
    summary(fault,peak,lost);
    return error || lost || ((fault|stats.flags)&(CAPTURE_STALLED|INPUT_ERROR|NO_WAVE));
}
#else
#define main replay_main
#include "../firmware/main.c"
#undef main
#endif
int main(int argc,char **argv){
    if(argc<2 || argc>4)return 2;
    if(argc==4){
        char *end;
        long lag=strtol(argv[3],&end,10);
        if(end==argv[3] || *end || lag<0 || lag>10 || !align_optical((unsigned)lag))return 2;
    }
    if(argc>=3){
        int peaks[5],fl;
        FILE *file=fopen(argv[2],"r");
        if(!file)return 2;
        int n=fscanf(file,"%d%d%d%d%d%d",&fl,peaks,peaks+1,peaks+2,peaks+3,peaks+4);
        fclose(file);
        if(n!=6 || !calibrate(peaks,fl))return 2;
    }
    return replay_main(2,argv);
}
