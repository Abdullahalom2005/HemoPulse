// PS01 host simulation. A mock ADC raises half and full transfer interrupts.
// The simulated clock advances at idle priority. No file I/O in capture.
#include "pipeline.h"
#include "channel_sync.h"
#include "dma.h"
#ifndef ARM_IMAGE
#include "replay_setup.h"
#endif
#include "FreeRTOS.h"
#include "task.h"

static Dma adc;
static unsigned done,finished,put,get,txlost,producer_error;
static Event tx[HP_CAPACITY];
static TaskHandle_t acquisition,classify,telemetry;
static StaticTask_t control[4];
static StackType_t stacks[4][384];
#ifdef ARM_IMAGE
// Simulation mailbox. A peripheral model supplies a byte count then words.
// Read status bit 0 for a new half, bit 1 for input failure.
#define REG(n) (*(volatile uint32_t *)(0x40000000u+4u*(n)))
#endif

static void Clock_Task(void *arg){
    (void)arg;
    for(unsigned seq=0;;seq++){
        DmaHalf *h=dma_begin(&adc,seq);
        if(!h)break;
#ifdef ARM_IMAGE
        while(!(REG(0)&1)){}
        unsigned bytes=REG(1),err=REG(0)&2;
        if(bytes>sizeof h->pairs)break;
        for(unsigned j=0;j<bytes/4;j++){
            unsigned v=REG(2);
            h->pairs[j]=(Sample){(uint16_t)v,(uint16_t)(v>>16)};
        }
        REG(0)=0;
#else
        unsigned bytes=fread(h->pairs,1,sizeof h->pairs,stdin);
        unsigned err=ferror(stdin);
#endif
        unsigned flags=(err || bytes%4 || (!seq && !bytes))?INPUT_ERROR:0;
        if(!dma_complete(&adc,seq,bytes/4,flags))break;
        xTaskNotifyGive(acquisition);
        if(flags || bytes<sizeof h->pairs || READ(done))vTaskSuspend(NULL);
    }
    WRITE(producer_error,1);
    xTaskNotifyGive(acquisition);
    vTaskSuspend(NULL);
}

static void Pulse_ISR_Task(void *arg){
    (void)arg;
    for(;;){
        ulTaskNotifyTake(pdFALSE,portMAX_DELAY);
        DmaHalf *h=dma_take(&adc);
        if(!h || READ(producer_error)){
            fault|=INPUT_ERROR|LOSS;
            WRITE(done,1);
        }else{
            unsigned n=h->count;
            fault|=h->flags;
            for(unsigned i=0;i<n;i+=32){
                unsigned k=0;
                while(k<32 && i+k<n){
                    Sample x=h->pairs[i+k];
                    if(x.z>4095 || x.s>4095){fault|=INPUT_ERROR; n=i+k; break;}
                    capture(x);
                    k++;
                }
                if(k)service_sync(h->pairs+i,k);
            }
            dma_release(&adc);
            if(n<HALF || (fault&INPUT_ERROR)){
                if(active){fault|=INPUT_ERROR;overlap_cancel();}
                WRITE(done,1);
            }
        }
        xTaskNotifyGive(classify);
        if(READ(done))vTaskSuspend(NULL);
    }
}

void Classify_Task(void *arg){
    (void)arg;
    for(;;){
        ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
        Event events[3];
        int n;
        while((n=classify_next(events))){
            for(int i=0;i<n;i++){
                if(put-READ(get)>=HP_CAPACITY){txlost++;continue;}
                tx[put%HP_CAPACITY]=events[i];
                WRITE(put,put+1);
            }
        }
        if(READ(done) && out==READ(in))WRITE(finished,1);
        xTaskNotifyGive(telemetry);
        if(READ(finished))vTaskSuspend(NULL);
    }
}

static void Telemetry_Task(void *arg){
    (void)arg;
    for(;;){
        ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
        while(get!=READ(put)){
            emit(tx[get%HP_CAPACITY]);
            WRITE(get,get+1);
        }
        if(READ(finished) && get==READ(put)){
            summary(fault,peak,lost+txlost);
            int bad=lost || txlost || ((fault|stats.flags)&FATAL_FLAGS);
#ifdef ARM_IMAGE
            REG(4)=bad?2:1;
            vTaskSuspend(NULL);
#else
            exit(bad || fflush(stdout) || ferror(stdout) ? 1 : 0);
#endif
        }
    }
}

#ifdef ARM_IMAGE
int main(void){
#else
int main(int argc,char **argv){
    if(setup_replay(argc,argv) || !freopen(argv[1],"rb",stdin))return 2;
#endif
    TaskHandle_t clock_task=xTaskCreateStatic(Clock_Task,"Clock",384,NULL,1,stacks[0],control);
    telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,2,stacks[1],control+1);
    classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,3,stacks[2],control+2);
    acquisition=xTaskCreateStatic(Pulse_ISR_Task,"ADC",384,NULL,4,stacks[3],control+3);
    if(!clock_task || !telemetry || !classify || !acquisition)return 3;
    vTaskStartScheduler();
    return 3;
}
