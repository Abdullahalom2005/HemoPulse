// Synchronous host block consumer. Stop on publication so the completed
// waveform stays owned by the consumer until splitting has finished.
#ifdef AUTO_SYNC
#include "acquisition.h"
#include "channel_sync.h"
#include "overlap.h"
static void consume(void){
    while(out!=in){
        Pulse source=ring[out++%HP_CAPACITY],parts[3];
        int n=0;
#ifdef OVERLAP
        if(source.s && !source.qc)n=overlap_split(&source,parts);
#endif
        if(!n)parts[n++]=source;
        for(int i=0;i<n;i++){
            Event e=decide(parts[i]);
            record_event(e);
            emit(e);
        }
    }
}
static int replay_main(int argc,char **argv){
    (void)argc;
    FILE *f=fopen(argv[1],"rb");
    if(!f)return 2;
    Sample buf[32];
    size_t bytes;
    while((bytes=fread(buf,1,sizeof buf,f))){
        if(bytes%sizeof(Sample))fault|=INPUT_ERROR;
        unsigned n=bytes/sizeof(Sample),i=0;
        while(i<n){
            do{capture(buf[i++]);}while(i<n && in==out);
            if(in!=out)consume();
        }
        service_sync(buf,n);
    }
    int error=ferror(f);
    fclose(f);
    if(active){
#ifdef OVERLAP
        overlap_cancel();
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
