#include <windows.h>
#include "acquisition.h"
#include "overlap.h"
#include "reconstruction.h"
#include "templates.h"

void publish(void){}
int main(void){
    LARGE_INTEGER freq,start,end;
    QueryPerformanceFrequency(&freq);
    puts("width,gap,method,iterations,mean_ns,slowest_batch_mean_ns");
    for(int index=0;index<27;index+=12){
        int w=16+2*(index/3);
        for(int pair=0;pair<2;pair++){
            int gap=pair?w/4:0;
            Pulse input={.n=w+gap};
            for(int i=0;i<input.n;i++){
                int a=i<w?templates[index][i]*5:0;
                int b=pair && i>=gap?templates[index][i-gap]/2:0;
                int z=(a+b)*Q,s=(65*a+115*b)/100*Q;
                overlap_sample(i,z,s);
                if(z>input.h)input.h=z;
                if(s>input.s)input.s=s;
                input.sum+=z;
            }
            long long total=0,worst=0;
            int method;
            for(int batch=0;batch<20;batch++){
                QueryPerformanceCounter(&start);
                for(int i=0;i<100;i++){
                    Pulse parts[3];
                    int n=reconstruct(input,parts,&method);
                    for(int j=0;j<n;j++){
                        Quality q=quality(parts[j],3*Q,0,0,method);
                        record_event(qualify(decide(parts[j]),q.score));
                    }
                }
                QueryPerformanceCounter(&end);
                long long ticks=end.QuadPart-start.QuadPart;
                total+=ticks;
                if(ticks>worst)worst=ticks;
            }
            printf("%d,%d,%d,2000,%ld,%ld\n",w,gap,method,
                   (long)(total*500000/freq.QuadPart),(long)(worst*10000000/freq.QuadPart));
        }
    }
    return 0;
}
