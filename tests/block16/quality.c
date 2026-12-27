#define QUALITY
#define BARE
#include "replay.c"
int calibrate(const int *,int);
int main(int argc,char **argv){
    if(argc!=2)return 2;
    int g=atoi(argv[1]),peaks[5]={g,g,g,g,g};
    if(!calibrate(peaks,1))return 3;
    FILE *src=fopen("input","rb"),*events=fopen("events","wb");
    if(!src||!events)return 4;
    size_t n;
    while((n=fread(input_half,4,256,src))){
        process_half(n);
        while(out!=in){
            Event e=decide(ring[out++%HP_CAPACITY]);
            record_event(e);
            emit(e);
            if(fwrite(&e,sizeof e,1,events)!=1)return 5;
        }
    }
    if(ferror(src)||fclose(events)||lost)return 6;
    if(active)fault|=INPUT_ERROR;
    return finish_run();
}
