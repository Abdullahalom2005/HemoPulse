#include "acquisition.h"
#ifdef RTOS
#include "FreeRTOS.h"
#include "task.h"
static TaskHandle_t classify,telemetry;
static StaticTask_t control[3];
static StackType_t stacks[3][384];
#endif
#define HALF 256
static Sample dma[2][HALF];
static volatile unsigned status;
static Event tx[HP_CAPACITY];
static unsigned put,get,txlost;
static volatile int done,finished;
static void Pulse_ISR_Task(void *arg){
 (void)arg;
 for(unsigned block=0;;block++){
   Sample *buf=dma[block%2];
   size_t n=fread(buf,sizeof(Sample),HALF,stdin);
   status=1u<<(block%2);
   for(size_t i=0;i<n;i++)capture(buf[i]);
   status=0;
   if(n<HALF){if(active)publish();done=1;}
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
     summary(fault,peak,lost+txlost);
     exit(ferror(stdin)||lost||txlost||
          ((fault|stats.flags)&(CAPTURE_STALLED|INPUT_ERROR|NO_WAVE))?1:0);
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
 xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,3,stacks[2],control+2);
 vTaskStartScheduler();return 3;
#else
 while(1){Pulse_ISR_Task(NULL);Classify_Task(NULL);Telemetry_Task(NULL);}
#endif
}

#endif

