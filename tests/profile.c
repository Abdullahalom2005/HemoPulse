#include <windows.h>
#include "dsp.h"
int main(void){
 LARGE_INTEGER start,end,f;
 QueryPerformanceFrequency(&f);
 volatile Pulse p={.start=10,.n=20,.h=1400*Q,.s=900*Q,.sum=14000LL*Q};
 volatile int check=0;
 long long worst=0,total=0;
 for(int i=0;i<1000;i++){
    p.n=i%2?20:40;
    QueryPerformanceCounter(&start);
    for(int j=0;j<1000;j++){
      Event e=decide(p);record_event(e);check+=e.kind;
    }
    QueryPerformanceCounter(&end);
    long long dt=end.QuadPart-start.QuadPart;
    total+=dt;if(dt>worst)worst=dt;
 }
 printf("mean ns/event %ld, slowest batch ns/event %ld, checksum %d\n",
 (long)(total*1000/f.QuadPart),(long)(worst*1000000/f.QuadPart),check);
}
