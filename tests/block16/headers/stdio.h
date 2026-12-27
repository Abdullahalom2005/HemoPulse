#include <stddef.h>
#include <stdarg.h>
typedef void FILE;
extern FILE *stdin,*stderr;
FILE *freopen(const char*,const char*,FILE*);
int ferror(FILE*);int feof(FILE*);size_t fread(void*,size_t,size_t,FILE*);
int sprintf(char*,const char*,...); int vsnprintf(char*,size_t,const char*,va_list);
int printf(const char*,...);int fprintf(FILE*,const char*,...);
