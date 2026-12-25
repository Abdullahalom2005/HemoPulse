#include "acquisition.h"

#include <assert.h>
int main(void){
 for(int i=0;i<129;i++){
   for(int j=0;j<250;j++){
     Sample x={512,512};
     if(j>=30&&j<50){x.z+=1000;x.s+=600;}
     capture(x);
   }
   if(i==127){assert(in==128&&lost==0&&peak==128);}
 }
 assert(lost==1&&in==128);
 Classify_Task(NULL);
 assert(out==128&&stats.count[0]==128);
 puts("128 buffered events recovered; overload detected at event 129");
 return 0;
}

