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
    while((bytes=fread(buf,1,sizeof buf,f))){
        if(bytes%sizeof(Sample))fault|=INPUT_ERROR;
        unsigned n=bytes/sizeof(Sample),i=0;
        while(i<n){
            capture(buf[i++]);
#ifndef BATCH_REPLAY
            if(in!=out)consume();
#endif
        }
        service_sync(buf,n);
#ifdef BATCH_REPLAY
        pending+=n;
        if(pending==256){consume();pending=0;}
#endif
    }
    consume(); // drain completed pulses in the final partial block
    int error=ferror(f);
    fclose(f);
    if(active){
#ifdef OVERLAP
        overlap_cancel();
#endif
#ifdef BATCH_REPLAY
        // A missing falling edge makes the final measurement incomplete.
        if(!(p.qc&CAPTURE_STALLED))fault|=INPUT_ERROR;
        p.qc|=UNRELIABLE;
#endif
        publish();
        consume();
    }
    if(error)fault|=INPUT_ERROR;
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
