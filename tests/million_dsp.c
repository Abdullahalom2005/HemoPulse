#include "acquisition.h"
#include "reconstruction.h"
#include "overlap.h"
#include "templates.h"
#include "channel_sync.h"
#include <time.h>

static unsigned ready,methods[4],wrong,missed,extra;
void publish(void){ready++;}
static unsigned state=18737;
static unsigned draw(void){
    state=1664525u*state+1013904223u;
    return state>>8;
}
static void group(int period,int pair){
    int shape=draw()%27,width=16+2*(shape/3),gap=(width+2)/5;
    int red=pair || (draw()&1);
    int h=red?1100+draw()%500:64+draw()%120;
    int small=pair?64+draw()%120:0;
    unsigned seen=0;
    Sample block[32];
    unsigned used=0;
    for(int i=-50;i<period-50;i++){
        int a=i>=0 && i<width?h*templates[shape][i]/256:0;
        int b=i>=gap && i<gap+width?small*templates[shape][i-gap]/256:0;
        Sample x={510+a+b+draw()%5,510+((red?65:115)*a+115*b)/100+draw()%5};
        capture(x);
        block[used++]=x;
        if(used==32 || i==period-51){service_sync(block,used);used=0;}
        if(!ready)continue;
        ready=0;
        Pulse parts[3];
        int method,n=reconstruct(p,parts,&method);
        methods[method]++;
        for(int j=0;j<n;j++){
            Event e=decide(parts[j]);
            Quality q=quality(parts[j],window_noise(),fault,0,method);
            if(q.score<60 && e.kind!=AXIS)e.kind=UNKNOWN;
            if(e.kind!=(!seen && red?RBC:PLT))wrong++;
            record_event(e);
            seen++;
        }
    }
    unsigned expected=1+pair;
    if(seen<expected)missed+=expected-seen;
    if(seen>expected)extra+=seen-expected;
}

int main(void){
    puts("mode,truth,samples,detected,missed,extra,wrong_labels,single,valley,template,residual,fault,elapsed_ms");
    unsigned count=0;
    for(int mode=0;mode<3;mode++){
        int n=mode==0?978000:mode==1?2000:10000;
        int period=mode==1?250:500;
        unsigned before=stats.total;
        wrong=missed=extra=0;
        for(int j=0;j<4;j++)methods[j]=0;
        clock_t start=clock();
        for(int i=0;i<n;i++)group(period,mode==2);
        unsigned ms=(unsigned)((clock()-start)*1000LL/CLOCKS_PER_SEC);
        unsigned truth=mode==2?2*n:n;
        printf("%s,%u,%d,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u\n",
               mode==0?"steady":mode==1?"burst":"overlap",truth,n*period,
               stats.total-before,missed,extra,wrong,methods[0],methods[1],methods[2],methods[3],fault,ms);
        fflush(stdout);
        count+=truth;
        if(stats.total-before+missed!=truth+extra || active || fault)return 1;
    }
    return count!=1000000;
}
