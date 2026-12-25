#include "acquisition.h"
unsigned in,out,peak,lost;
Pulse ring[HP_CAPACITY];
void publish(void){
 unsigned used=in-READ(out);
 if(used>=HP_CAPACITY){lost++;return;}
 if(++used>peak)peak=used;
 ring[in%HP_CAPACITY]=p;WRITE(in,in+1);
}

