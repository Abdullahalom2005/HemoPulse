#include "acquisition.h"
#ifdef RTOS
#include "FreeRTOS.h"
#include "task.h"
static TaskHandle_t classify,telemetry;
#ifdef HP_WIN32_IDLE_STARTUP
static TaskHandle_t capture_task;
static unsigned idle_ready;
void vApplicationIdleHook(void){
 if(capture_task != NULL && !READ(idle_ready)){
   /* Set once before giving. Capture may immediately preempt Idle. */
   WRITE(idle_ready,1u);
   xTaskNotifyGive(capture_task);
 }
}
#endif
static StaticTask_t control[3];
static StackType_t stacks[3][384];
#endif
#define HALF 256
/* Provisional UART bit for malformed or incomplete input, pending team review. */
enum { INPUT_ERROR = 1u << 11 };
_Static_assert(sizeof(Sample)==4, "expected two 16-bit ADC readings");
static int saw_pair;
static Sample dma[2][HALF];
static Event tx[HP_CAPACITY];
static unsigned put,get,txlost;
static volatile int done,finished;

/* One producer and one consumer, both called synchronously in this replay.
   Each state transition publishes the preceding payload or releases the slot.
   Only the producer advances produced, only the consumer advances consumed. */
enum DmaState { DMA_FREE, DMA_FILLING, DMA_READY, DMA_READING };
typedef struct { unsigned state, count; } DmaHalf;
static DmaHalf halves[2];
static unsigned produced,consumed;

static Sample *dma_begin(unsigned block){
 DmaHalf *h=&halves[block%2];
 if(block!=produced || READ(h->state)!=DMA_FREE)return NULL;
 WRITE(h->state,DMA_FILLING);
 return dma[block%2];
}

static int dma_complete(unsigned block,size_t count){
 DmaHalf *h=&halves[block%2];
 if(block!=produced || READ(h->state)!=DMA_FILLING || count>HALF)return 0;
 /* An empty EOF read cancels the reservation without a transfer. */
 if(!count){WRITE(h->state,DMA_FREE);return 1;}
 h->count=(unsigned)count;
 produced++;
 WRITE(h->state,DMA_READY);
 return 1;
}

static int dma_consume(unsigned block){
 DmaHalf *h=&halves[block%2];
 if(block!=consumed || READ(h->state)!=DMA_READY)return 0;
 WRITE(h->state,DMA_READING);
 const Sample *buf=dma[block%2];
 for(unsigned i=0;i<h->count;i++){
   capture(buf[i]);
   if(buf[i].z>4095 || buf[i].s>4095){
     fault|=INPUT_ERROR;
     break;
   }
 }
 consumed++;
 WRITE(h->state,DMA_FREE);
 return 1;
}

static void replay_half(unsigned block){
 Sample *buf=dma_begin(block);
 if(!buf){fault|=INPUT_ERROR;return;}
 /* A whole-item fread hides a trailing 1-3 bytes. */
 size_t bytes=fread(buf,1,sizeof dma[0],stdin);
 size_t n=bytes/sizeof *buf;
 if(!dma_complete(block,n) || (n && !dma_consume(block))){
   fault|=INPUT_ERROR;
   return;
 }
 if(n)saw_pair=1;
 if(bytes<sizeof dma[0] || ferror(stdin)){
   if(ferror(stdin) || !feof(stdin) || !saw_pair || bytes%sizeof *buf || active)
     fault|=INPUT_ERROR;
   done=1;
 }
}

static void Pulse_ISR_Task(void *arg){
 (void)arg;
#ifdef HP_WIN32_IDLE_STARTUP
 /* Let the native Idle thread finish startup before the first DMA batch.
    All other tasks must block at startup. Reserve Capture slot 0 until ready. */
 while(!READ(idle_ready)){
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
 }
#endif
 /* Host replay re-enters here after each 16-half batch. */
 for(unsigned block=produced;;block++){
   replay_half(block);
   if(fault&INPUT_ERROR)done=1;
#ifdef RTOS
   if(done || block%16==15)xTaskNotifyGive(classify);
   if(done)vTaskSuspend(NULL);
   if(block%16==15)vTaskDelay(1);
#else
   if(done||block%16==15)return;
#endif
 }
}
void Classify_Task(void *arg){
 (void)arg;
 for(;;){
#ifdef RTOS
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
#endif
   while(out!=READ(in)){
     Event e=decide(ring[out%HP_CAPACITY]);WRITE(out,out+1);
     record_event(e);
     if(put-READ(get)<HP_CAPACITY){tx[put%HP_CAPACITY]=e;WRITE(put,put+1);}else txlost++;
   }
   finished=done && out==READ(in);
#ifdef RTOS
   xTaskNotifyGive(telemetry);
   if(finished)vTaskSuspend(NULL);
#else
   return;
#endif
 }
}
static void Telemetry_Task(void *arg){
 (void)arg;
 for(;;){
#ifdef RTOS
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
#endif
   while(get!=READ(put)){emit(tx[get%HP_CAPACITY]);WRITE(get,get+1);}
   if(finished && get==READ(put)){
     /* Drain completed events before invalidating the run. */
     if(fault&INPUT_ERROR){
       unsigned losses=lost+txlost;
       frame("F,%u,%u,%u",fault|stats.flags|(losses?LOSS:0u),peak,losses);
       exit(1);
     }
     summary(fault,peak,lost+txlost);
     exit(ferror(stdin)||lost||txlost?1:0);
   }
#ifndef RTOS
   return;
#endif
 }
}
#ifndef STALL_TEST
int main(int argc,char **argv){
 if(argc!=2||!freopen(argv[1],"rb",stdin))return 2;
#ifdef RTOS
 telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,1,stacks[0],control);
 classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,2,stacks[1],control+1);
#ifdef HP_WIN32_IDLE_STARTUP
 capture_task=xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,3,stacks[2],control+2);
 if(!capture_task || !classify || !telemetry)return 4;
#else
 xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,3,stacks[2],control+2);
#endif
 vTaskStartScheduler();return 3;
#else
 while(1){Pulse_ISR_Task(NULL);Classify_Task(NULL);Telemetry_Task(NULL);}
#endif
}

#endif

