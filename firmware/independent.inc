/* Finite desktop mock included by main.c. Only the tick source writes
   produced, offset and source_stopped. No downstream credit or file I/O
   in source_step. Input storage is host-only, never a target allocation. */
#include <string.h>
static Sample *source_data;
static unsigned samples,offset,fragment,armed,source_stopped,stop_request;
static unsigned overrun_state,source_error;
static void Telemetry_Task(void *);

static int load_source(const char *path){
 FILE *f=fopen(path,"rb");
 if(!f)return 0;
 long bytes;
 if(fseek(f,0,SEEK_END) || (bytes=ftell(f))<0 ||
    (unsigned long)bytes>INT_MAX || fseek(f,0,SEEK_SET)){
   fclose(f);return 0;
 }
 source_data=malloc(bytes?(size_t)bytes:1u);
 int ok=source_data && fread(source_data,1,(size_t)bytes,f)==(size_t)bytes &&
        !ferror(f) && fgetc(f)==EOF && !ferror(f);
 if(fclose(f) || !ok){free(source_data);return 0;}
 samples=(unsigned)bytes/sizeof(Sample);
 fragment=(unsigned)bytes%sizeof(Sample);
 return 1;
}

/* Reserve the next destination immediately at transfer completion.
   A busy half stops the source without overwriting either payload. */
static int reserve_half(void){
 if(dma_begin(produced))return 1;
 unsigned state=READ(halves[produced%2].state);
 if(state==DMA_READY || state==DMA_READING)overrun_state=state;
 else source_error=1;
 return 0;
}
static void source_step(void){
 if(READ(source_stopped))return;
 if(READ(stop_request)){
   DmaHalf *h=&halves[produced%2];
   if(READ(h->state)==DMA_FILLING)WRITE(h->state,DMA_FREE);
 }else if(offset<samples && (offset || reserve_half())){
   if(READ(halves[produced%2].state)!=DMA_FILLING){
     source_error=1;
     WRITE(source_stopped,1u);
     return;
   }
   unsigned n=samples-offset;
   if(n>HALF)n=HALF;
   memcpy(dma[produced%2],source_data+offset,n*sizeof(Sample));
   offset+=n;
   if(!dma_complete(produced,n))source_error=1;
   else if(offset<samples && reserve_half())return;
 }
 WRITE(source_stopped,1u);
}

/* Snapshot stop BEFORE reading ownership. A final publication that races
   this check either gets drained here or leaves a pending notification. */
static int capture_step(void){
 int stopped=READ(source_stopped);
 DmaHalf *h=&halves[consumed%2];
 if(!(fault&INPUT_ERROR) && READ(h->state)==DMA_READY){
   if(!dma_consume(consumed))exit(5);
   if(fault&INPUT_ERROR)WRITE(stop_request,1u);
   return 1;
 }
 if(!stopped)return 0;
 if(source_error)exit(5);
 if(fault&INPUT_ERROR){
   for(unsigned i=0;i<2;i++)
     if(READ(halves[i].state)==DMA_READY)WRITE(halves[i].state,DMA_FREE);
 }else if(!overrun_state && (!samples || fragment || active))fault|=INPUT_ERROR;
 overlap_cancel();
 WRITE(done,1);
 return 2;
}

#ifdef RTOS
#if !defined(HP_WIN32_IDLE_STARTUP) || !configUSE_TICK_HOOK
#error Independent mock needs the Win32 idle startup and tick hook
#endif
_Static_assert(configNUMBER_OF_CORES==1 && configUSE_PREEMPTION==1,
               "single-core preemptive mock only");
void vApplicationTickHook(void){
 static unsigned ticks;
 if(!READ(armed) || READ(source_stopped))return;
 /* Fixed desktop demonstration cadence. No physical time correspondence. */
 if(++ticks<10)return;
 ticks=0;
 source_step();
 BaseType_t higher=pdFALSE;
 vTaskNotifyGiveFromISR(capture_task,&higher);
 portYIELD_FROM_ISR(higher);
}
static void Pulse_ISR_Task(void *arg){
 (void)arg;
 while(!READ(idle_ready))ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
 WRITE(armed,1u);
 for(;;){
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
   int status;
   while((status=capture_step())!=0){
     xTaskNotifyGive(classify);
     if(status==2)vTaskSuspend(NULL);
   }
 }
}
#else
/* Deterministic host driver. Tests can postpone either downstream task
   without delaying the next transfer or modifying the capture algorithm. */
static void drive(unsigned dsp_period,unsigned uart_period,unsigned hold){
 unsigned step=0;
 for(;;){
   source_step();
   ++step;
   if(step<=hold && !READ(source_stopped))continue;
   int status;
   while((status=capture_step())!=0){
     if(status==2 || consumed%dsp_period==0)Classify_Task(NULL);
     if(status==2 || consumed%uart_period==0)Telemetry_Task(NULL);
     if(status==2)exit(5);
   }
 }
}
static void independent_host(void){drive(1,1,0);}
#endif
