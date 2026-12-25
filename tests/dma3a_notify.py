"""DMA-3A: private Windows FreeRTOS task-notification test.
Run python -B tests/dma3a_notify.py from the repo root. Requires MinGW GCC.
No production edits. The extra task is a paced test source at priority 1;
it waits for capture acknowledgments. No independent clock, ISR, physical DMA,
overload, memory-ordering or real-time claims. Synthetic valid inputs only.
"""
import argparse
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import dma_boundaries as d

C = r"""
#define main unused_replay_entry
#include "main.c"
#undef main

#ifndef HP_WIN32_IDLE_STARTUP
#error Expected the Win32 idle handshake
#endif
_Static_assert(configTASK_NOTIFICATION_ARRAY_ENTRIES==2,"two slots required");
_Static_assert(configUSE_PREEMPTION==1,"requires preemption");
enum { BOOT=0, DATA=1, FULL=32 };
static TaskHandle_t source;
static StaticTask_t source_control;
static StackType_t source_stack[384];
static unsigned mode, pairs, blocks, ack, phase, notices;
extern unsigned tick;

/* Avoid printing or taking stdio locks in the probe tasks. */
static void verify(int ok,int code){if(!ok)exit(code);}
static void give(TaskHandle_t task,unsigned slot){
 verify(xTaskNotifyGiveIndexed(task,slot)==pdPASS,10);
}
static unsigned take(unsigned slot){
 return ulTaskNotifyTakeIndexed(slot,pdTRUE,portMAX_DELAY);
}

static void producer(void *unused){
 (void)unused;
 /* Capture is blocked on BOOT. Accumulate two DATA tokens without
    publishing a descriptor. Neither may bypass the real idle hook. */
 verify(!READ(idle_ready) && READ(phase)==0,11);
 give(capture_task,DATA);
 give(capture_task,DATA);
 verify(READ(phase)==0,12);
 verify(take(BOOT)==1 && READ(phase)==1,13);
 /* Capture now waits for DATA. BOOT alone must not complete that wait. */
 give(capture_task,BOOT);
 verify(READ(phase)==1 && READ(ack)==0,14);
 for(unsigned b=0;b<blocks;){
   unsigned batch=mode==1 ? 2 : (mode==2 && b%3==0 ? 2 : 1);
   if(batch>blocks-b)batch=blocks-b;
   for(unsigned k=0;k<batch;k++,b++){
     Sample *dst=dma_begin(b);
     verify(dst!=NULL,15);
     unsigned n=pairs-b*HALF;
     if(n>HALF)n=HALF;
     for(unsigned j=0;j<n;j++){
       unsigned t=b*HALF+j;
       unsigned high=t>=30 && (t-30)%250<20;
       dst[j]=high ? (Sample){1952,1448}:(Sample){512,512};
     }
     verify(dma_complete(b,n),16);
   }
   /* One signal per batch. READY slots, not token counts, carry the data. */
   give(capture_task,DATA);
   verify(take(DATA)==1 && READ(ack)==b,17);
   verify(READ(out)==READ(in),18); /* priority 2 ran before source resumed */
 }
 /* EOF is a separate wake with no fabricated empty DMA descriptor. */
 WRITE(phase,2u);
 give(capture_task,DATA);
 vTaskSuspend(NULL);
 exit(19);
}

static void receiver(void *unused){
 (void)unused;
 verify(take(BOOT)==1 && READ(idle_ready),20);
 verify(ulTaskNotifyTakeIndexed(DATA,pdTRUE,0)==2,21);
 verify(ulTaskNotifyTakeIndexed(DATA,pdTRUE,0)==0,22);
 WRITE(phase,1u);
 give(source,BOOT);
 for(;;){
   verify(take(DATA)==1,23);
   if(!notices)verify(ulTaskNotifyTakeIndexed(BOOT,pdTRUE,0)==1,24);
   if(READ(phase)==2){
     verify(consumed==blocks && tick==pairs && !active && !fault && !lost,25);
     verify(READ(halves[0].state)==DMA_FREE && READ(halves[1].state)==DMA_FREE,26);
     unsigned expected=mode==0 ? blocks :
         (mode==1 ? (blocks+1)/2 : 2*(blocks/3)+(blocks%3!=0));
     verify(notices==expected,27);
     done=1;
     xTaskNotifyGive(classify);
     vTaskSuspend(NULL);
     exit(28);
   }
   unsigned first=consumed;
   while(READ(halves[consumed%2].state)==DMA_READY){
     verify(dma_consume(consumed),29);
   }
   verify(consumed>first && consumed-first<=2,30);
   notices++;
   WRITE(ack,consumed);
   xTaskNotifyGive(classify);
   give(source,DATA);
 }
}

int main(int argc,char **argv){
 if(argc!=2)return 2;
 mode=(unsigned)atoi(argv[1]);
 if(mode>2)return 3;
 pairs=FULL*HALF+(mode==2 ? 120u:0u);
 blocks=(pairs+HALF-1)/HALF;
 telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,1,stacks[0],control);
 classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,2,stacks[1],control+1);
 capture_task=xTaskCreateStatic(receiver,"ADC",384,NULL,3,stacks[2],control+2);
 source=xTaskCreateStatic(producer,"Source",384,NULL,1,source_stack,&source_control);
 verify(telemetry && classify && capture_task && source,31);
 vTaskStartScheduler();
 return 32;
}
"""


def compile_probe(folder):
    src = folder/"notify.c"
    src.write_text(C, encoding="ascii")
    fw = d.ROOT/"firmware"
    exe = folder/"notify.exe"
    modules = [fw/(name+".c") for name in
               "dsp calibration classifier statistics anomaly uart acquisition ring_buffer".split()]
    flags = ["gcc","-O2","-std=c11","-DRTOS","-DconfigTASK_NOTIFICATION_ARRAY_ENTRIES=2",
             "-I"+str(fw),"-Ivendor/include","-Ivendor/win"]
    sp.run(flags+[src,*modules,"vendor/tasks.c","vendor/list.c","vendor/queue.c",
                  "vendor/win/port.c","-lwinmm","-o",exe],cwd=d.ROOT,check=True)
    return exe


def check(exe,mode):
    pairs = 32*256+(120 if mode==2 else 0)
    starts = tuple(range(30,pairs-21,250))
    p=sp.run([exe,str(mode)],cwd=d.ROOT,stdin=sp.DEVNULL,capture_output=True,timeout=10)
    if p.returncode:
        raise ValueError(f"probe exit {p.returncode}, stderr={p.stderr[:160]!r}")
    frames=d.decode(p.stdout)
    d.check_valid(d.Case("probe",b"",starts),frames,p.returncode)
    peak=frames[-3][1][1]
    if peak> (2 if mode==0 else 3):
        raise ValueError(f"unexpected capture peak {peak}")
    return peak


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials",type=int,default=20,help="fresh launches per mode")
    trials=parser.parse_args().trials
    if trials<1:
        parser.error("trials must be positive")
    labels=("single", "two-ready", "mixed-tail")
    peaks=[set() for _ in labels]
    failures=0
    with TemporaryDirectory(prefix="hp_notify_") as tmp:
        exe=compile_probe(Path(tmp))
        for trial in range(trials):
            for mode,label in enumerate(labels):
                try:
                    peaks[mode].add(check(exe,mode))
                except (ValueError,sp.TimeoutExpired) as exc:
                    print(f"FAIL {label} trial={trial+1} {exc}",flush=True)
                    failures+=1
                    if failures>=3:
                        return 1
    total=trials*len(labels)
    for label,values in zip(labels,peaks):
        print(label,"observed capture peaks",sorted(values))
    print(f"{total-failures}/{total} task handoff checks passed")
    return int(bool(failures))


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,sp.CalledProcessError) as exc:
        sys.exit(f"Build or launch failed: {exc}")
