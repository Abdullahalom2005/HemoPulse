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
static volatile unsigned status;
static Event tx[HP_CAPACITY];
static unsigned put,get,txlost;
static volatile int done,finished;
static void Pulse_ISR_Task(void *arg){
 (void)arg;
#ifdef HP_WIN32_IDLE_STARTUP
 /* Let the native Idle thread finish startup before the first DMA batch.
    All other tasks must block at startup. Reserve Capture slot 0 until ready. */
 while(!READ(idle_ready)){
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
 }
#endif
 for(unsigned block=0;;block++){
   Sample *buf=dma[block%2];
   /* A whole-item fread hides a trailing 1-3 bytes. */
   size_t bytes=fread(buf,1,sizeof dma[0],stdin);
   size_t n=bytes/sizeof *buf;
   if(n)saw_pair=1;
   status=1u<<(block%2);
   for(size_t i=0;i<n;i++){
     capture(buf[i]);
     if(buf[i].z>4095 || buf[i].s>4095){
       fault|=INPUT_ERROR;
       break;
     }
   }
   status=0;
   if(bytes<sizeof dma[0] || ferror(stdin)){
     if(ferror(stdin) || !feof(stdin) || !saw_pair || bytes%sizeof *buf || active)
       fault|=INPUT_ERROR;
     done=1;
   }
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

