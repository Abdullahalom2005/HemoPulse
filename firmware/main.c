#ifdef HP_REPLAY_BATCH_ACK
#if !defined(RTOS) || !defined(_WIN32) || defined(STALL_TEST) || defined(HP_DMA_VIRTUAL)
#error HP_REPLAY_BATCH_ACK requires the standalone Win32 RTOS build
#endif
#include <io.h>
#include <fcntl.h>
#endif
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
#if defined(HP_ADAPTIVE_INDEPENDENT) && (defined(HP_ADAPTIVE_REPLAY) || defined(HP_REPLAY_BATCH_ACK))
#error Independent acquisition cannot use replay credits
#endif
#if defined(HP_ADAPTIVE_REPLAY) || defined(HP_ADAPTIVE_INDEPENDENT)
#define HP_ADAPTIVE_PIPELINE
#endif
#ifdef HP_ADAPTIVE_PIPELINE
/* Desktop experiments only. No hardware timing claim. */
#if !defined(DSP_EXPERIMENT) || !defined(AUTO_SYNC) || !defined(SHARED_GUARD) || !defined(OVERLAP) || defined(RECONSTRUCT) || defined(HP_DMA_VIRTUAL) || defined(STALL_TEST)
#error Invalid adaptive replay configuration
#endif
#if defined(RTOS) && defined(HP_ADAPTIVE_REPLAY) && !defined(HP_REPLAY_BATCH_ACK)
#error Adaptive RTOS replay needs the finite-file producer
#endif
#include "channel_sync.h"
#include "overlap.h"
_Static_assert(WAVE_SLOTS==3,"adaptive replay requires three waveform slots");
#endif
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
_Static_assert(sizeof(Sample)==4, "expected two 16-bit ADC readings");
#ifndef HP_DMA_VIRTUAL
static int saw_pair;
#endif
static Sample dma[2][HALF];
static Event tx[HP_CAPACITY];
static unsigned put,get,txlost;
static volatile int done,finished;

/* One producer and one consumer, each with a private sequence counter.
   Each state transition publishes the preceding payload or releases the slot.
   Only the producer advances produced, only the consumer advances consumed. */
enum DmaState { DMA_FREE, DMA_FILLING, DMA_READY, DMA_READING };
#ifdef HP_REPLAY_BATCH_ACK
typedef struct { unsigned state, count, seq, flags; } DmaHalf;
#else
typedef struct { unsigned state, count; } DmaHalf;
#endif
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
#ifndef HP_REPLAY_BATCH_ACK
 /* In streaming replay even an empty terminal descriptor is ordered. */
 if(!count){WRITE(h->state,DMA_FREE);return 1;}
#endif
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
#ifdef HP_ADAPTIVE_PIPELINE
 /* Capture owns the baseline and this half until DMA_FREE. Match the
    synchronous reference's 32-pair sync cadence, including short tails. */
 unsigned used=0;
 while(used<h->count){
   Sample x=buf[used];
   if(x.z>4095 || x.s>4095){
     if(x.z>4095)fault|=ZFAIL;
     if(x.s>4095)fault|=SFAIL;
     fault|=INPUT_ERROR;
     break;
   }
   capture(x);
   if(++used%32==0)service_sync(buf+used-32,32);
 }
 if(used%32)service_sync(buf+used-used%32,used%32);
#else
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
#endif
 consumed++;
 WRITE(h->state,DMA_FREE);
 return 1;
}

#ifdef HP_ADAPTIVE_INDEPENDENT
#include "independent.inc"
#elif defined(HP_REPLAY_BATCH_ACK)
/* Finite file replay only. Compile ALL kernel units with two notification
   entries. Backpressure belongs to Feed, never to a hardware DMA source.
   The source runs above the three application tasks. On one core Capture
   cannot request abort between Feed's last abort check and publication.
   No RTOS wait is allowed in that interval. Only use finite inputs whose
   writers can finish without waiting for output: fread can block the port. */
enum { HP_FEED_PRIORITY=4, HP_CAPTURE_PRIORITY=3 };
_Static_assert(configNUMBER_OF_CORES==1 && configUSE_PREEMPTION==1,
               "streaming replay requires one preemptive core");
_Static_assert(HP_FEED_PRIORITY>HP_CAPTURE_PRIORITY && HP_CAPTURE_PRIORITY>2,
               "Feed must outrank Capture, then DSP and UART");
_Static_assert(configTASK_NOTIFICATION_ARRAY_ENTRIES>=2,"need a separate DMA wake slot");
_Static_assert(configMAX_PRIORITIES>HP_FEED_PRIORITY,"need Feed priority 4");
#ifdef HP_ADAPTIVE_REPLAY
/* Give DSP and UART a turn after each half, including empty batches. */
enum { REPLAY_BATCH=1 };
#else
enum { REPLAY_BATCH=16 };
#endif
enum { DMA_WAKE=1, HP_PARTIAL_PAIR=1, HP_STREAM_END=2, HP_READ_ERROR=4 };
static TaskHandle_t feeder;
static StaticTask_t feed_tcb;
static StackType_t feed_stack[384];
static unsigned abort_req,producer_stopped,cap_seq,cls_seq,tel_seq;

static void Producer_Task(void *arg){
 (void)arg;
 ulTaskNotifyTake(pdTRUE,portMAX_DELAY); /* released after idle startup */
 unsigned expected=0;
 while(!READ(abort_req)){
   unsigned b=produced;
   DmaHalf *h=&halves[b%2];
   while(READ(h->state)!=DMA_FREE && !READ(abort_req))
     ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
   if(READ(abort_req))break;
   Sample *buf=dma_begin(b);
   if(!buf)exit(5); /* impossible ownership violation */
   size_t bytes=0;
   unsigned flags=0;
   while(bytes<sizeof dma[0] && !READ(abort_req)){
     size_t got=fread((unsigned char*)buf+bytes,1,sizeof dma[0]-bytes,stdin);
     bytes+=got;
     if(ferror(stdin)){flags=HP_STREAM_END|HP_READ_ERROR;break;}
     if(feof(stdin)){flags=HP_STREAM_END;break;}
     if(!got){flags=HP_STREAM_END|HP_READ_ERROR;break;}
   }
   if(READ(abort_req)){
     WRITE(h->state,DMA_FREE);
     break;
   }
   if(bytes%sizeof *buf)flags|=HP_STREAM_END|HP_PARTIAL_PAIR;
   h->seq=b;
   h->flags=flags;
   if(!dma_complete(b,bytes/sizeof *buf))exit(5);
   if(flags&HP_STREAM_END)break;
   xTaskNotifyGiveIndexed(capture_task,DMA_WAKE);
   if(produced%REPLAY_BATCH==0){
     /* At most one outstanding batch. A slot wake cannot grant credit. */
     ++expected;
     while(!READ(abort_req) && READ(tel_seq)!=expected)
       ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
   }
 }
 WRITE(producer_stopped,1u);
 xTaskNotifyGiveIndexed(capture_task,DMA_WAKE);
 vTaskSuspend(NULL);
}

static void Pulse_ISR_Task(void *arg){
 (void)arg;
 while(!READ(idle_ready))ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
 xTaskNotifyGive(feeder);
 unsigned batch=0;
 for(;;){
   DmaHalf *h=&halves[consumed%2];
   while(READ(h->state)!=DMA_READY)
     ulTaskNotifyTakeIndexed(DMA_WAKE,pdTRUE,portMAX_DELAY);
   unsigned flags=h->flags;
   if(h->count)saw_pair=1;
   if(h->seq!=consumed || !dma_consume(consumed))fault|=INPUT_ERROR;
   if((flags&HP_STREAM_END) && (!saw_pair || active || (flags&(HP_READ_ERROR|HP_PARTIAL_PAIR))))
     fault|=INPUT_ERROR;
   if((flags&HP_STREAM_END) || (fault&INPUT_ERROR)){
     if(fault&INPUT_ERROR){
       WRITE(abort_req,1u);
       if(!READ(producer_stopped))xTaskNotifyGive(feeder);
     }
     while(!READ(producer_stopped))
       ulTaskNotifyTakeIndexed(DMA_WAKE,pdTRUE,portMAX_DELAY);
     /* Feed no longer touches descriptors or stdin. Only it frees FILLING. */
     for(unsigned i=0;i<2;i++){
       unsigned state=READ(halves[i].state);
       if(state==DMA_READY && READ(abort_req))WRITE(halves[i].state,DMA_FREE);
       else if(state!=DMA_FREE)exit(5);
     }
#ifdef HP_ADAPTIVE_REPLAY
     overlap_cancel(); /* discard only the producer's unfinished window */
#endif
     WRITE(done,1);
     WRITE(cap_seq,++batch);
     xTaskNotifyGive(classify);
     vTaskSuspend(NULL);
   }
   xTaskNotifyGive(feeder);
   if(consumed%REPLAY_BATCH==0){
     WRITE(cap_seq,++batch);
     xTaskNotifyGive(classify);
   }
 }
}
#elif !defined(HP_DMA_VIRTUAL)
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
#ifdef HP_ADAPTIVE_REPLAY
   if(done)overlap_cancel();
   return;
#else
   if(done||block%16==15)return;
#endif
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
#ifdef HP_REPLAY_BATCH_ACK
   unsigned token=READ(cap_seq);
   if(token!=READ(cls_seq)+1u)exit(5);
#endif
   while(out!=READ(in)){
#ifdef HP_ADAPTIVE_PIPELINE
     Pulse source=ring[out%HP_CAPACITY],parts[3];
     int count=source.s && !source.qc ? overlap_split(&source,parts) : 0;
     if(!count)parts[count++]=source;
     WRITE(out,out+1);
     for(int i=0;i<count;i++){
       Event e=decide(parts[i]);
       record_event(e);
       if(put-READ(get)<HP_CAPACITY){tx[put%HP_CAPACITY]=e;WRITE(put,put+1);}else txlost++;
     }
#else
     Event e=decide(ring[out%HP_CAPACITY]);WRITE(out,out+1);
     record_event(e);
     if(put-READ(get)<HP_CAPACITY){tx[put%HP_CAPACITY]=e;WRITE(put,put+1);}else txlost++;
#endif
   }
#ifdef HP_REPLAY_BATCH_ACK
   WRITE(finished,READ(done) && out==READ(in));
   WRITE(cls_seq,token);
#elif defined(HP_ADAPTIVE_INDEPENDENT)
   WRITE(finished,READ(done) && out==READ(in));
#else
   finished=done && out==READ(in);
#endif
#ifdef RTOS
   xTaskNotifyGive(telemetry);
#ifdef HP_REPLAY_BATCH_ACK
   if(READ(finished))vTaskSuspend(NULL);
#else
   if(finished)vTaskSuspend(NULL);
#endif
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
#ifdef HP_REPLAY_BATCH_ACK
   unsigned token=READ(cls_seq);
   if(token!=READ(tel_seq)+1u)exit(5);
#endif
   while(get!=READ(put)){emit(tx[get%HP_CAPACITY]);WRITE(get,get+1);}
#ifdef HP_REPLAY_BATCH_ACK
   if(READ(finished) && get==READ(put)){
     if(!READ(producer_stopped) || token!=READ(cap_seq))exit(5);
#elif defined(HP_ADAPTIVE_INDEPENDENT)
   if(READ(finished) && get==READ(put)){
#else
   if(finished && get==READ(put)){
#endif
#ifdef HP_ADAPTIVE_PIPELINE
     fprintf(stderr,"ADAPT skip=%u cap=%u tx=%u total=%u peak=%u\n",
             overlap_skipped(),lost,txlost,stats.total,peak);
#endif
#ifdef HP_ADAPTIVE_INDEPENDENT
     if(!READ(source_stopped) || READ(halves[0].state)!=DMA_FREE ||
        READ(halves[1].state)!=DMA_FREE)exit(5);
     if(overrun_state){
       fprintf(stderr,"OVR block=%u state=%s\n",produced,
               overrun_state==DMA_READY?"READY":"READING");
       frame("F,%u,%u,%u",fault|stats.flags|LOSS,peak,lost+txlost);
       exit(8);
     }
#endif
     /* Drain completed events before invalidating the run. */
     if(fault&INPUT_ERROR){
       unsigned losses=lost+txlost;
       frame("F,%u,%u,%u",fault|stats.flags|(losses?LOSS:0u),peak,losses);
       exit(1);
     }
     summary(fault,peak,lost+txlost);
     int failed=lost||txlost||
          ((fault|stats.flags)&(CAPTURE_STALLED|INPUT_ERROR|NO_WAVE));
#ifndef HP_REPLAY_BATCH_ACK
     failed=failed||ferror(stdin);
#endif
     exit(failed?1:0);
   }
#ifdef HP_REPLAY_BATCH_ACK
   /* A quiet batch earns the same credit as one containing events. */
   WRITE(tel_seq,token);
   xTaskNotifyGive(feeder);
#endif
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
#ifdef HP_ADAPTIVE_INDEPENDENT
 if(argc!=2 || !load_source(argv[1]))return 2;
#elif defined(HP_REPLAY_BATCH_ACK)
 if(argc!=2)return 2;
 if(argv[1][0]=='-' && !argv[1][1]){
   if(_setmode(0,_O_BINARY)==-1)return 2;
 }else if(!freopen(argv[1],"rb",stdin))return 2;
#else
 if(argc!=2||!freopen(argv[1],"rb",stdin))return 2;
#endif
#ifdef RTOS
 telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,1,stacks[0],control);
 classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,2,stacks[1],control+1);
#ifdef HP_WIN32_IDLE_STARTUP
#ifdef HP_REPLAY_BATCH_ACK
 capture_task=xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,HP_CAPTURE_PRIORITY,stacks[2],control+2);
#else
 capture_task=xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,3,stacks[2],control+2);
#endif
 if(!capture_task || !classify || !telemetry)return 4;
#ifdef HP_REPLAY_BATCH_ACK
 feeder=xTaskCreateStatic(Producer_Task,"Feed",384,NULL,HP_FEED_PRIORITY,feed_stack,&feed_tcb);
 if(!feeder)return 4;
#endif
#else
 xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,3,stacks[2],control+2);
#endif
 vTaskStartScheduler();return 3;
#else
#ifdef HP_ADAPTIVE_INDEPENDENT
 independent_host();
 return 5;
#else
 while(1){Pulse_ISR_Task(NULL);Classify_Task(NULL);Telemetry_Task(NULL);}
#endif
#endif
}

#endif

