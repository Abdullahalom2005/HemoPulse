// Single-threaded host harness. Finish processing each buffer before reuse.
#include "acquisition.h"
#include "overlap.h"
#include "reconstruction.h"
#include "channel_sync.h"

static int ready;
void publish(void){ready=1;}

static void finish(int incomplete){
    Pulse parts[3];
    int method=SINGLE,n=1;
    if(!incomplete && p.s && !p.qc)n=reconstruct(p,parts,&method);
    else parts[0]=p;
    for(int i=0;i<n;i++){
        Pulse part=parts[i];
        Quality q=quality(part,window_noise(),fault,incomplete,method);
        Event e=decide(part);
        int original=e.kind;
        e=qualify(e,q.score);
        fprintf(stderr,"%u,%u,%d,%d,%d,%d,%d,%d\n",p.start,e.t,method,q.score,
                q.reasons,q.score>=60,original,window_noise());
        record_event(e);
        emit(e);
    }
    ready=0;
}

int main(int argc,char **argv){
    if(argc!=2)return 2;
    FILE *f=fopen(argv[1],"rb");
    if(!f)return 2;
    Sample block[32];
    size_t bytes;
    while((bytes=fread(block,1,sizeof block,f))){
        if(bytes%sizeof(Sample))fault|=INPUT_ERROR;
        unsigned n=bytes/sizeof(Sample);
        for(unsigned i=0;i<n;i++){
            capture(block[i]);
            if(ready)finish(0);
        }
        service_sync(block,n);
    }
    if(ferror(f))fault|=INPUT_ERROR;
    fclose(f);
    if(active){fault|=INPUT_ERROR;finish(1);}
    summary(fault,0,0);
    return !!((fault|stats.flags)&(INPUT_ERROR|CAPTURE_STALLED|NO_WAVE));
}
