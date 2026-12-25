// Keep the team's host main intact. Accept optional reference measurements.
#define main replay_main
#include "../firmware/main.c"
#undef main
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
