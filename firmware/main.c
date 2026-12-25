#ifdef HP_DMA_VIRTUAL
#if defined(RTOS) || defined(STALL_TEST)
#error HP_DMA_VIRTUAL is a standalone host replay
#endif
#ifdef __MINGW32__
#define __USE_MINGW_ANSI_STDIO 1
#endif
static int pair_due(unsigned j,unsigned n);
#endif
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
#ifndef HP_DMA_VIRTUAL
static int saw_pair;
#endif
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
#ifdef HP_DMA_VIRTUAL
   if(!pair_due(i+1,h->count))break;
#endif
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

#ifndef HP_DMA_VIRTUAL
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
#endif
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
#ifdef HP_DMA_VIRTUAL
/* Optional finite-file simulator: virtual.exe input.bin block delay cost.
   16 cycles per pair, default 8 cycles capture work per pair. Only the
   specified zero-based block has injected delay and total service cost.
   Downstream work takes zero virtual time. No real-time or RTOS claims.
   A file setup/read error exits 2-4. Internal violations exit 6-7.
   Reuse conflicts exit 8 on stderr, without a valid aggregate frame. */
/* One pending fill. The file is staged into the reserved half, but it
   remains unreadable until the last pair's virtual arrival. */
typedef unsigned long long Time;
static Time now, ready_at, start_at;
static unsigned left, pending, terminal[2], bad_tail[2], stopped;
static unsigned cost, overrun, overrun_block, cancelled;
static Time collision_time;
extern unsigned tick;

static void reserve(void){
 unsigned i=produced%2;
 Sample *x=dma_begin(produced);
 if(!x){
   overrun=READ(halves[i].state);
   if(overrun!=DMA_READY && overrun!=DMA_READING)exit(6);
   overrun_block=produced-2;
   collision_time=ready_at;
   stopped=1;
   return;
 }
 size_t bytes=left<sizeof dma[0] ? left:sizeof dma[0];
 if(fread(x,1,bytes,stdin)!=bytes || ferror(stdin))exit(4);
 left-=(unsigned)bytes;
 pending=(unsigned)(bytes/sizeof *x);
 if(!pending)exit(6);
 terminal[i]=left<sizeof *x;
 bad_tail[i]=terminal[i] && (left>0 || bytes%sizeof *x!=0);
 ready_at+=(Time)pending*16;
}

/* Pump all due completions, even while capture is in DMA_READING.
   A ready second half immediately causes a reuse attempt if data remains. */
static void advance(Time until,int include_equal){
 if(until<now)exit(6);
 while(!stopped && (ready_at<until || (include_equal && ready_at==until))){
   unsigned i=produced%2;
   if(!dma_complete(produced,pending))exit(6);
   if(terminal[i])stopped=1;
   else reserve();
 }
 now=until;
}

static int pair_due(unsigned j,unsigned n){
 /* Model ceil(cost * j / n) cycles since dispatch. A release at the
    reuse deadline wins the tie. Never feed the detector after a collision. */
 Time end=start_at+((Time)cost*j+n-1)/n;
 advance(end,end<start_at+cost);
 return !overrun;
}

/* The virtual producer is quiescent before the supervisor discards
   later descriptors. This is not a protocol for concurrent threads. */
static void cancel(void){
 stopped=1;
 for(unsigned i=0;i<2;i++){
   unsigned s=READ(halves[i].state);
   if(s==DMA_READING)exit(6);
   if(s!=DMA_FREE){cancelled++;WRITE(halves[i].state,DMA_FREE);}
 }
}

static int cycles_arg(const char *s,unsigned *value){
 unsigned n=0;
 if(!*s)return 0;
 for(;*s;s++){
   unsigned digit=(unsigned)(*s-'0');
   if(digit>9 || n>(UINT_MAX-digit)/10)return 0;
   n=n*10+digit;
 }
 *value=n;
 return 1;
}

int main(int argc,char **argv){
 if(argc!=5 || !freopen(argv[1],"rb",stdin))return 2;
 unsigned inject,delay,work;
 if(!cycles_arg(argv[2],&inject) || !cycles_arg(argv[3],&delay) ||
    !cycles_arg(argv[4],&work) || !work)return 2;
 if(fseek(stdin,0,SEEK_END))return 3;
 long bytes=ftell(stdin);
 if(bytes<0 || (unsigned long)bytes>UINT_MAX || fseek(stdin,0,SEEK_SET))return 3;
 left=(unsigned)bytes;
 if(left<sizeof(Sample)){fault|=INPUT_ERROR;done=1;stopped=1;}
 else reserve();
 while(!done){
   unsigned b=consumed,i=b%2;
   if(READ(halves[i].state)!=DMA_READY){
     if(stopped || ready_at<now)return 6;
     advance(ready_at,1);
   }
   if(overrun)break;
   if(READ(halves[i].state)!=DMA_READY)return 6;
   advance(now+(b==inject ? delay:0),1);
   if(overrun)break;
   unsigned last=terminal[i],tail=bad_tail[i];
   cost=b==inject ? work:halves[i].count*8;
   start_at=now;
   if(!dma_consume(b))return 7;
   if(overrun)break;
   if(last && (tail || active))fault|=INPUT_ERROR;
   if(fault&INPUT_ERROR)cancel();
   else advance(now,1);
   if(overrun)break;
   done=last || (fault&INPUT_ERROR);
   if(!done){Classify_Task(NULL);Telemetry_Task(NULL);}
 }
 if(overrun){
   /* Discard the uncommitted half. Earlier halves have already drained. */
   cancel();
   fprintf(stderr,"OVERRUN %u %s %llu\n",overrun_block,
           overrun==DMA_READY ? "READY":"READING",collision_time);
   return 8;
 }
 if(!stopped || READ(halves[0].state)!=DMA_FREE || READ(halves[1].state)!=DMA_FREE)return 6;
 fprintf(stderr,"END %u %u\n",tick,cancelled);
 Classify_Task(NULL);
 Telemetry_Task(NULL);
 return 5;
}
#elif !defined(STALL_TEST)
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

