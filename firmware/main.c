#include "pipeline.h"
#ifdef AUTO_SYNC
#include "channel_sync.h"
#endif
#ifdef RTOS
#include "FreeRTOS.h"
#include "task.h"
static TaskHandle_t classify,telemetry;
#ifdef AUTO_SYNC
// Host-only clock. Pend a DMA interrupt when the three higher-priority
// tasks are idle. This tests scheduling order, not real-time throughput.
static TaskHandle_t acquisition;
static StaticTask_t clock_control;
static StackType_t clock_stack[384];
static void Clock_Task(void *arg){
 (void)arg;
 for(;;)xTaskNotifyGive(acquisition);
}
#endif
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
#if defined(RTOS) && defined(AUTO_SYNC)
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
#endif
   size_t bytes=fread(buf,1,sizeof dma[0],stdin);
   size_t n=bytes/sizeof(Sample);
   if(bytes%sizeof(Sample) || ferror(stdin))fault|=INPUT_ERROR;
   for(size_t i=0;i<n;i++){
     if(buf[i].z>4095 || buf[i].s>4095){
       fault|=INPUT_ERROR;
       n=i;
       break;
     }
   }
   status=1u<<(block%2);
#ifdef AUTO_SYNC
   for(size_t i=0;i<n;i+=32){
     unsigned count=n-i<32?n-i:32;
     for(unsigned j=0;j<count;j++)capture(buf[i+j]);
     service_sync(buf+i,count);
   }
#else
   for(size_t i=0;i<n;i++)capture(buf[i]);
#endif
   status=0;
   if(n<HALF){
     if(active){
       fault|=INPUT_ERROR;
#ifdef OVERLAP
       overlap_cancel();
#endif
     }
     done=1;
   }
#ifdef AUTO_SYNC
   xTaskNotifyGive(classify);
   if(done)vTaskSuspend(NULL);
#else
#ifdef RTOS
   if(done || block%16==15)xTaskNotifyGive(classify);
   if(done)vTaskSuspend(NULL);
   if(block%16==15)vTaskDelay(1);
#else
   if(done||block%16==15)return;
#endif
#endif
 }
}
void Classify_Task(void *arg){
 (void)arg;
 for(;;){
#ifdef RTOS
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
#endif
   Event events[3];
   int count;
   while((count=classify_next(events))!=0){
     for(int i=0;i<count;i++){
       if(put-READ(get)<HP_CAPACITY){
         tx[put%HP_CAPACITY]=events[i];
         WRITE(put,put+1);
       }else txlost++;
     }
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
#ifdef AUTO_SYNC
 xTaskCreateStatic(Clock_Task,"Clock",384,NULL,1,clock_stack,&clock_control);
 telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,2,stacks[0],control);
 classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,3,stacks[1],control+1);
 acquisition=xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,4,stacks[2],control+2);
#else
 telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,1,stacks[0],control);
 classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,2,stacks[1],control+1);
 xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,3,stacks[2],control+2);
#endif
 vTaskStartScheduler();return 3;
#else
 while(1){Pulse_ISR_Task(NULL);Classify_Task(NULL);Telemetry_Task(NULL);}
#endif
}

#endif

