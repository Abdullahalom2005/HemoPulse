#include "dsp.h"
#include <stdarg.h>
void frame(const char *format,...){
 static unsigned seq;
 char buf[200];va_list args;
 int n=sprintf(buf,"%u,",seq++);
 va_start(args,format);vsnprintf(buf+n,sizeof(buf)-n,format,args);va_end(args);
 unsigned crc=65535;
 for(char *c=buf;*c;c++){
    if(*c==10){*c=0;break;}
    crc^=(unsigned)*c<<8;
    for(int i=0;i<8;i++)crc=((crc<<1)^((crc&32768)?4129:0))&65535;
 }
 printf("%s*%04X\n",buf,crc);
}

void emit(Event e){
 frame("E,%u,%d,%d,%d,%d,%d,%d,%d\n",e.t,e.kind,e.confidence,e.h,e.s,e.a,e.w,e.r);
}

