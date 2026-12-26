"""DMA-3B Win32 probe. Run python -B tests/dma3b_producer.py.
Private FreeRTOS build. Preloaded fixtures, one DMA completion every eight
ticks, independent of task acknowledgments. Tick spacing is intentionally
slow and does not represent 5 MSPS. No real DMA, cache or WCET claims.
The two forced collisions use private exit codes 8/9 and no UART summary.
"""
import argparse
from pathlib import Path
import shutil
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import dma_boundaries as d
import input_integrity as integrity

C = r"""
#include "acquisition.h"
static void probe_capture(Sample);
#define capture probe_capture
#define main original_entry
#include "main.c"
#undef main
#undef capture
#ifndef HP_WIN32_IDLE_STARTUP
#error Win32 idle startup required
#endif
_Static_assert(configTASK_NOTIFICATION_ARRAY_ENTRIES==2 && configUSE_TICK_HOOK==1,
               "every kernel unit needs the same probe config");

enum { DATA=1, NORMAL=0, HOLD_READY=1, HOLD_READING=2, TWO_READY=3 };
enum { RUN=0, END=1, CANCEL=2, BUSY_READY=8, BUSY_READING=9, INTERNAL=33 };
static Sample input[17*HALF];
static unsigned pairs,fragment,mode;
static unsigned armed,stop_request,result;
static unsigned cursor,pending,wait_ticks;
extern unsigned tick;
static void check(int ok,int code){if(!ok)exit(code);}

static void wake(void){
 BaseType_t higher=pdFALSE;
 vTaskNotifyGiveIndexedFromISR(capture_task,DATA,&higher);
 portYIELD_FROM_ISR(higher);
}

static void finish_source(unsigned reason){
 WRITE(result,reason);
 wake();
}

/* Single producer. No allocation, stdio, waiting or task API in this hook. */
static void stage(void){
 unsigned i=produced%2;
 Sample *p=dma_begin(produced);
 if(!p){
   unsigned state=READ(halves[i].state);
   finish_source(state==DMA_READY ? BUSY_READY :
                 state==DMA_READING ? BUSY_READING : INTERNAL);
   return;
 }
 pending=pairs-cursor;
 if(pending>HALF)pending=HALF;
 for(unsigned j=0;j<pending;j++)p[j]=input[cursor+j];
 wait_ticks=8;
}

void vApplicationTickHook(void){
 if(!READ(armed) || READ(result)!=RUN)return;
 if(READ(stop_request)){finish_source(CANCEL);return;}
 if(!pairs){finish_source(END);return;}
 if(!pending){stage();return;}
 if(--wait_ticks)return;
 if(!dma_complete(produced,pending)){finish_source(INTERNAL);return;}
 cursor+=pending;
 pending=0;
 if(cursor==pairs){finish_source(END);return;}
 /* The next fill is attempted immediately, before the consumer wakes. */
 stage();
 if(READ(result)!=RUN)return;
 if((mode==HOLD_READY || mode==TWO_READY) && produced==1)return;
 wake();
}

static void wait_data(void){
 check(ulTaskNotifyTakeIndexed(DATA,pdTRUE,portMAX_DELAY)>0,34);
}

static void probe_capture(Sample x){
 /* Pause inside DMA_READING on the first pair of a specific test only. */
 if(mode==HOLD_READING && !tick && READ(result)==RUN)wait_data();
 if(READ(result)<BUSY_READY)capture(x);
}

static void receiver(void *arg){
 (void)arg;
 check(ulTaskNotifyTakeIndexed(0,pdTRUE,portMAX_DELAY)==1 && READ(idle_ready),35);
 WRITE(armed,1u);
 for(;;){
   wait_data();
   while(READ(result)<BUSY_READY && READ(halves[consumed%2].state)==DMA_READY){
     check(dma_consume(consumed),36);
     if(fault&INPUT_ERROR){
       WRITE(stop_request,1u);
       while(READ(result)==RUN)wait_data();
       break;
     }
   }
   unsigned reason=READ(result);
   if(reason==RUN){xTaskNotifyGive(classify);continue;}
   /* END may arrive between the last empty check and observing result.
      Acquire END first, then recheck descriptors before declaring EOF. */
   if(reason==END && !(fault&INPUT_ERROR) &&
      READ(halves[consumed%2].state)==DMA_READY)continue;
   check(reason!=INTERNAL,37);
   unsigned discarded=0;
   for(unsigned i=0;i<2;i++){
     unsigned state=READ(halves[i].state);
     check(state!=DMA_READING,38);
     if(state!=DMA_FREE){discarded++;WRITE(halves[i].state,DMA_FREE);}
   }
   if(reason==BUSY_READY || reason==BUSY_READING){
     check(cursor==512 && !tick && discarded==(reason==BUSY_READY ? 2u:1u),39);
     exit((int)reason);
   }
   if(fault&INPUT_ERROR){
     check(tick==100 && discarded==1,40);
     check(reason==(mode==TWO_READY ? END:CANCEL),41);
   }else{
     check(reason==END && !discarded && tick==pairs && consumed==(pairs+HALF-1)/HALF,42);
     if(!pairs || fragment || active)fault|=INPUT_ERROR;
   }
   done=1;
   xTaskNotifyGive(classify);
   vTaskSuspend(NULL);
   exit(43);
 }
}

int main(int argc,char **argv){
 if(argc!=3 || !freopen(argv[1],"rb",stdin))return 2;
 mode=(unsigned)atoi(argv[2]);
 size_t bytes=fread(input,1,sizeof input,stdin);
 if(ferror(stdin) || bytes==sizeof input || mode>TWO_READY)return 3;
 pairs=(unsigned)(bytes/sizeof(Sample));
 fragment=(unsigned)(bytes%sizeof(Sample));
 telemetry=xTaskCreateStatic(Telemetry_Task,"UART",384,NULL,1,stacks[0],control);
 classify=xTaskCreateStatic(Classify_Task,"DSP",384,NULL,2,stacks[1],control+1);
 capture_task=xTaskCreateStatic(receiver,"ADC",384,NULL,3,stacks[2],control+2);
 check(telemetry && classify && capture_task,44);
 vTaskStartScheduler();
 return 45;
}
"""


def compile_probe(tmp):
    fw=tmp/"firmware"
    fw.mkdir()
    for f in (d.ROOT/"firmware").iterdir():
        if f.suffix in (".c",".h"):
            shutil.copyfile(f,fw/f.name)
    config=fw/"FreeRTOSConfig.h"
    original=config.read_text(encoding="utf-8")
    key="#define configUSE_TICK_HOOK 0"
    if original.count(key)!=1 or "configTASK_NOTIFICATION_ARRAY_ENTRIES" in original:
        raise ValueError("Unexpected config; review before running the probe")
    config.write_text(original.replace(key,"#define configUSE_TICK_HOOK 1\n"
                                      "#define configTASK_NOTIFICATION_ARRAY_ENTRIES 2"),
                      encoding="utf-8")
    src=tmp/"producer.c"
    src.write_text(C,encoding="ascii")
    exe=tmp/"producer.exe"
    # Match build.py and link exactly one detector.
    modules = [fw / (name + ".c") for name in
               "dsp calibration classifier statistics anomaly uart acquisition ring_buffer".split()]
    sp.run(["gcc","-O2","-std=c11","-DRTOS","-I"+str(fw),"-Ivendor/include","-Ivendor/win",
            src,*modules,"vendor/tasks.c","vendor/list.c","vendor/queue.c",
            "vendor/win/port.c","-lwinmm","-o",exe],cwd=d.ROOT,check=True)
    return exe


def fixtures():
    for name,n,starts,mode in (
        ("batch",4096,tuple(range(30,4096-21,250)),0),
        ("two-ready",512,(30,246,400),3),
        ("short",280,(246,),0),
        ("one",256,(234,),0)):
        yield name,d.waveform(n,starts),mode,starts,None
    yield "empty",b"",0,(),0
    yield "fragment",d.QUIET[:3],0,(),0
    yield "tail",d.waveform(512,(30,246))+d.QUIET[:3],3,(30,246),0
    yield "active",d.waveform(502,(30,))+d.HIGH*10,3,(30,),0
    for name,n,mode in (("abort-filling",768,0),("abort-ready",512,3)):
        data=bytearray(d.waveform(n,(30,300)))
        d.PAIR.pack_into(data,400,4096,512)
        yield name,bytes(data),mode,(30,),1
    for mode,name in ((1,"busy-ready"),(2,"busy-reading")):
        yield name,d.waveform(513,(30,280)),mode,(),None


def trial(exe,path,case):
    name,data,mode,starts,bits=case
    path.write_bytes(data)
    p=sp.run([exe,path,str(mode)],cwd=d.ROOT,stdin=sp.DEVNULL,
             capture_output=True,timeout=10)
    try:
        if mode in (1,2):
            if p.returncode!=7+mode or p.stdout:
                raise ValueError("wrong collision state or unexpected UART output")
        elif bits is not None:
            integrity.check(p,starts,bits)
        else:
            d.check_valid(d.Case(name,data,starts),d.decode(p.stdout),p.returncode)
    except ValueError as exc:
        raise ValueError(f"{exc}, exit={p.returncode}, stderr={p.stderr[:100]!r}") from exc


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials",type=int,default=5)
    count=parser.parse_args().trials
    if count<1:
        parser.error("trials must be positive")
    cases=list(fixtures())
    with TemporaryDirectory(prefix="hp_dma3b_") as folder:
        tmp=Path(folder)
        exe=compile_probe(tmp)
        ok=fail=0
        for case in cases:
            passed=0
            for i in range(count):
                try:
                    trial(exe,tmp/"pairs.bin",case)
                    passed+=1
                    ok+=1
                except (ValueError,sp.TimeoutExpired) as exc:
                    fail+=1
                    print(f"FAIL {case[0]} trial={i+1} {exc}",flush=True)
                    if fail>=3:
                        return 1
            print(f"{case[0]:16} {passed}/{count}",flush=True)
    print(f"{ok}/{len(cases)*count} DMA-3B checks passed (includes expected collisions)")
    return int(bool(fail))


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,sp.CalledProcessError) as exc:
        sys.exit(f"Build or launch failed: {exc}")
