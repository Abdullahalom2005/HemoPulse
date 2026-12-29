#include "dsp.h"
#include <stdarg.h>
#ifdef HP_RELEASE
// All firmware formats are integer-only. The largest summary has 11
// decimal fields and fits in 160 bytes including sequence and CRC.
static unsigned decimal(char *dst,unsigned v){
    unsigned n=0;
    do{dst[n++]='0'+v%10;v/=10;}while(v);
    for(unsigned i=0;i<n/2;i++){
        char c=dst[i];dst[i]=dst[n-i-1];dst[n-i-1]=c;
    }
    return n;
}
void frame(const char *format,...){
    static unsigned seq;
    char buf[160];
    unsigned n=decimal(buf,seq++);
    buf[n++]=',';
    va_list args;
    va_start(args,format);
    while(*format && *format!='\n'){
        if(*format!='%'){buf[n++]=*format++;continue;}
        format++;
        unsigned v;
        if(*format++=='d'){
            int x=va_arg(args,int);
            if(x<0)buf[n++]='-';
            v=x<0?0u-(unsigned)x:(unsigned)x;
        }else v=va_arg(args,unsigned);
        n+=decimal(buf+n,v);
    }
    va_end(args);
    unsigned crc=65535;
    for(unsigned j=0;j<n;j++){
        crc^=(unsigned)buf[j]<<8;
        for(int i=0;i<8;i++)crc=((crc<<1)^((crc&32768)?4129:0))&65535;
    }
    buf[n++]='*';
    for(int k=12;k>=0;k-=4)buf[n++]="0123456789ABCDEF"[(crc>>k)&15];
    buf[n++]='\n';
#ifdef ARM_IMAGE
    for(unsigned i=0;i<n;i++)*(volatile unsigned *)0x4000000cu=buf[i];
#else
    fwrite(buf,1,n,stdout);
#endif
}
#else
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

#endif
void emit(Event e){
#ifdef HP_RELEASE
 frame("E2,%u,%d,%d,%d,%d,%d,%d,%d,%u",e.t,e.kind,e.confidence,e.h,e.s,e.a,e.w,e.r,(unsigned)e.qc);
#else
 frame("E,%u,%d,%d,%d,%d,%d,%d,%d\n",e.t,e.kind,e.confidence,e.h,e.s,e.a,e.w,e.r);
#endif
}

