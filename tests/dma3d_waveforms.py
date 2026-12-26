"""Isolated DMA-3D experiment. Run from member1 root with Python 3 and GCC.
Reads the pinned DSP commit from local Git objects, with no checkout or writes
to the tree. Host uses deterministic half boundaries. Windows also exercises
FreeRTOS tasks with a preloaded tick-hook source (8 ticks/half, NOT real time).
The multi-slot adapter is experimental. Queue and slot pressure are distinct.
No ADC fault tests, new flag allocation, target timing or SRAM certification.
"""
import argparse
from pathlib import Path
import os
import binascii
import subprocess as sp
import tempfile
import struct
import sys

ROOT = Path.cwd()
REV = "55f48d314a0053920e376a847cfe6993627efada"
UNITS = "adaptive_dsp calibration classifier anomaly statistics uart ring_buffer channel_sync dsp".split()
HEADERS = "acquisition channel_sync classifier_thresholds dsp fixed_point overlap".split()

# Compile two private instances of the exact overlap algorithm. An eligible
# pulse advances the producer only after seal succeeds. The consumer advances
# only after checking the matching stamp, even for a non-split waveform.
SLOT = r"""
#define overlap_sample sample@
#define overlap_seal seal@
#define overlap_cancel cancel@
#define overlap_skipped skips@
#define overlap_split split@
#include "overlap.c"
int ready@(unsigned t){return __atomic_load_n(&owner,__ATOMIC_ACQUIRE)==READY && stamp==t;}
int free@(void){return __atomic_load_n(&owner,__ATOMIC_ACQUIRE)==FREE && !writing;}
"""
PROBE = r"""
#include "acquisition.h"
#include "channel_sync.h"
#include "overlap.h"
#include <assert.h>
static Sample sync_input[32];
static unsigned sync_n;
static void synced_capture(Sample x){
 capture(x);sync_input[sync_n++]=x;
 if(sync_n==32){service_sync(sync_input,32);sync_n=0;}
}
#define capture synced_capture
#define main unused_main
#include "main.c"
#undef main
#undef capture
#define DECL(i) void sample##i(int,int,int); int seal##i(unsigned); void cancel##i(void); \
 unsigned skips##i(void); int split##i(const Pulse*,Pulse*); int ready##i(unsigned); int free##i(void);
DECL(0)
DECL(1)
DECL(2)
static unsigned slots,wr,rd,sealed,released,group,txgroup,classified_groups,missing;
#define SLOT_FN(fn,idx) ((idx)==2?fn##2:((idx)==1?fn##1:fn##0))
static int all_free(void){return free0() && free1() && free2();}
void overlap_sample(int i,int a,int b){SLOT_FN(sample,wr)(i,a,b);}
void overlap_cancel(void){SLOT_FN(cancel,wr)();}
int overlap_seal(unsigned t){
 if(!SLOT_FN(seal,wr)(t))return 0;
 wr=(wr+1)%slots;sealed++;return 1;
}
unsigned overlap_skipped(void){return skips0()+skips1()+skips2();}
int overlap_split(const Pulse *src,Pulse parts[3]){
 int i=rd;
 if(!SLOT_FN(ready,i)(src->start))exit(21);
 int n=SLOT_FN(split,i)(src,parts);
 rd=(rd+1)%slots;released++;return n;
}
static void owner_check(void){
 Pulse q={.start=10,.n=20},parts[3];
 for(unsigned j=0;j<slots;j++){
   overlap_sample(0,Q,Q);overlap_cancel();
   assert(all_free());
   for(int k=0;k<20;k++)overlap_sample(k,10*Q,10*Q);
   assert(overlap_seal(q.start));
   Pulse stale=q;stale.start++;
   assert(!SLOT_FN(split,rd)(&stale,parts));
   assert(!overlap_split(&q,parts));
   assert(all_free());q.start++;
 }
 wr=rd=sealed=released=0;
}
#define LIMIT (256u*256u)
static Sample input[LIMIT];
static unsigned length,pos,pending;
static unsigned collision,ended;
static void stage(void){
 Sample *dst=dma_begin(produced);
 if(!dst){WRITE(collision,1u);return;}
 pending=length-pos;
 if(pending>HALF)pending=HALF;
 for(unsigned i=0;i<pending;i++)dst[i]=input[pos+i];
}
static void complete_half(void){
 if(!dma_complete(produced,pending)){WRITE(collision,1u);return;}
 pos+=pending;
 if(pos<length)stage();
 else WRITE(ended,1u);
}
static void classify_batch(void){
 while(out!=READ(in)){
   Pulse src=ring[out%HP_CAPACITY],parts[3];
   if(src.qc&NO_WAVE)missing++;
   int n=src.s && !src.qc ? overlap_split(&src,parts):0;
   if(!n)parts[n++]=src;
   WRITE(out,out+1);
   for(int i=0;i<n;i++){
     Event e=decide(parts[i]);record_event(e);
     if(put-READ(get)<HP_CAPACITY){tx[put%HP_CAPACITY]=e;WRITE(put,put+1);}
     else txlost++;
   }
 }
}
static void drain(void){
 while(get!=READ(put)){emit(tx[get%HP_CAPACITY]);WRITE(get,get+1);}
}
static void finish_probe(void){
 unsigned skipped=overlap_skipped();
 if(!all_free() || wr!=rd || released!=sealed || skipped!=missing || active ||
    consumed!=produced || out!=in || get!=put || pos!=length ||
    READ(halves[0].state)!=DMA_FREE || READ(halves[1].state)!=DMA_FREE)exit(22);
 summary(fault,peak,lost+txlost);
 fprintf(stderr,"RESULT %u %u %u %u %u %u %u\n",in,skipped,lost,txlost,stats.total,peak,sealed);
 exit(0); /* Harness completion. Python checks F/S separately. */
}
static int process_half(void){
 unsigned n=halves[consumed%2].count;
 if(!dma_consume(consumed))exit(23);
 return n!=HALF || !(consumed%group);
}
#ifdef RTOS
static unsigned armed,wait_ticks;
void vApplicationTickHook(void){
 if(!READ(armed)||READ(ended)||READ(collision))return;
 if(++wait_ticks<8)return;
 wait_ticks=0;complete_half();
 BaseType_t higher=pdFALSE;
 vTaskNotifyGiveIndexedFromISR(capture_task,1,&higher);
 portYIELD_FROM_ISR(higher);
}
static void receiver(void *arg){
 (void)arg;
 while(!READ(idle_ready))ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
 stage();WRITE(armed,1u);
 for(;;){
   ulTaskNotifyTakeIndexed(1,pdTRUE,portMAX_DELAY);
   if(READ(collision))exit(24);
   while(READ(halves[consumed%2].state)==DMA_READY){
     if(process_half())xTaskNotifyGive(classify);
   }
   if(READ(ended) && READ(halves[consumed%2].state)!=DMA_READY){
     WRITE(done,1);xTaskNotifyGive(classify);vTaskSuspend(NULL);
   }
 }
}
static void dsp_task(void *arg){
 (void)arg;
 for(;;){
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
   int last=READ(done);
   classify_batch();
   if(last){WRITE(finished,1);xTaskNotifyGive(telemetry);vTaskSuspend(NULL);}
   else if(!(++classified_groups%txgroup))xTaskNotifyGive(telemetry);
 }
}
static void tx_task(void *arg){
 (void)arg;
 for(;;){
   ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
   int last=READ(finished);
   drain();
   if(last)finish_probe();
 }
}
#endif
int main(int argc,char **argv){
 if(argc!=5)return 2;
 slots=atoi(argv[2]);group=atoi(argv[3]);txgroup=atoi(argv[4]);
 if((slots<1 || slots>3)||!group||!txgroup)return 3;
 FILE *f=fopen(argv[1],"rb");if(!f)return 4;
 size_t bytes=fread(input,1,sizeof input,f);
 if(!bytes || bytes%4 || bytes==sizeof input || ferror(f))return 5;
 fclose(f);length=bytes/4;
 owner_check();
#ifdef RTOS
 telemetry=xTaskCreateStatic(tx_task,"UART",384,NULL,1,stacks[0],control);
 classify=xTaskCreateStatic(dsp_task,"DSP",384,NULL,2,stacks[1],control+1);
 capture_task=xTaskCreateStatic(receiver,"ADC",384,NULL,3,stacks[2],control+2);
 if(!capture_task || !classify || !telemetry)return 6;
 vTaskStartScheduler();return 7;
#else
 stage();
 while(!ended){
   complete_half();if(collision)return 24;
   if(process_half() || ended){
      classify_batch();
      if(!(++classified_groups%txgroup)||ended)drain();
   }
 }
 finish_probe();
#endif
}
"""

def build(tmp, windows):
    def source(name):
        return sp.check_output(["git","show",REV+":"+name],cwd=ROOT)
    for name in [x+".h" for x in HEADERS]+[x+".c" for x in UNITS+["overlap"]]:
        (tmp/name).write_bytes(source("firmware/"+name))
    (tmp/"reference.c").write_bytes(source("tests/dsp_replay.c"))
    (tmp/"main.c").write_bytes((ROOT/"firmware/main.c").read_bytes())
    config=(ROOT/"firmware/FreeRTOSConfig.h").read_text()
    key="#define configUSE_TICK_HOOK 0"
    if config.count(key)!=1 or "configTASK_NOTIFICATION_ARRAY_ENTRIES" in config:
        raise ValueError("Unexpected config. Review the notification and tick hook settings.")
    (tmp/"FreeRTOSConfig.h").write_text(config.replace(key,
        "#define configUSE_TICK_HOOK 1\n#define configTASK_NOTIFICATION_ARRAY_ENTRIES 2"))
    for i in "012":
        (tmp/f"slot{i}.c").write_text(SLOT.replace("@",i))
    (tmp/"probe.c").write_text(PROBE)
    gcc=["gcc","-O2","-std=c11","-I.","-DDSP_EXPERIMENT","-DAUTO_SYNC","-DSHARED_GUARD","-DOVERLAP"]
    modules=[x+".c" for x in UNITS]
    def compile_exe(label, args):
        sp.run(gcc+args+["-o",label+".exe"],cwd=tmp,check=True)
        return tmp/(label+".exe")
    ref=compile_exe("sync",["reference.c","overlap.c"]+modules)
    probe=["probe.c","slot0.c","slot1.c","slot2.c",*modules]
    modes={"host":compile_exe("host",probe)}
    if windows:
        # MinGW.org uses the project's timeapi.h shim via the existing -I.
        # Keep member1 DSP headers out of the pinned DSP build.
        shim=ROOT/"firmware/timeapi.h"
        if shim.is_file():
            (tmp/"timeapi.h").write_bytes(shim.read_bytes())
        v=ROOT/"vendor"
        modes["rtos"]=compile_exe("rtos",["-DRTOS","-I"+str(v/"include"),"-I"+str(v/"win"),
            *probe,*[v/p for p in ("tasks.c","list.c","queue.c","win/port.c")],"-lwinmm"])
    return ref,modes

def stream(n,spacing,offset,pair):
    def sample(i):
        if not pair:
            return (1440,936)
        a,b=max(0,8-abs(i-7)),max(0,8-abs(i-21))
        return (80*(a+b),50*a+90*b)
    data=bytearray(struct.pack("<HH",512,512)*(offset+n*spacing+128))
    for j in range(n):
        for i in range(30 if pair else 20):
            z,s=sample(i)
            struct.pack_into("<HH",data,4*(offset+j*spacing+i),512+z,512+s)
    return data

def frames(p):
    if p.returncode:
        raise ValueError(f"exit {p.returncode}, stderr={p.stderr[-240:]!r}")
    rows=[]
    for i,line in enumerate(p.stdout.splitlines()):
        raw,star,crc=line.partition(b"*")
        if not star or crc.upper()!=b"%04X"%binascii.crc_hqx(raw,65535):
            raise ValueError(f"CRC failure {i}")
        seq,kind,*values=raw.decode("ascii").split(",")
        if seq!=str(i) or len(values)!={"E":8,"F":3,"S":11,"H":3,"P":1}.get(kind):
            raise ValueError(f"frame {i} mismatch")
        rows.append((kind,tuple(map(int,values))))
    return rows

def normalized(rows):
    return [(k,v[:1]+v[2:] if k=="S" else v) for k,v in rows]

def test(tmp,ref,modes,trials):
    path=tmp/"data.bin"
    def run(exe,*args):
        return sp.run([exe,path,*map(str,args)],capture_output=True,timeout=20)
    # name, pulses, spacing, phase, doublet, slots, halves per DSP wake,
    # DSP wakes per UART wake, expected missing waveforms, expected TX drops
    cases=[
        ("original",49,250,30,0,1,16,1,46,0),
        ("one-slot",49,250,30,0,1,1,1,4,0),
        ("two-slots",49,250,30,0,2,1,1,0,0),
        ("doublets",49,250,30,1,2,1,1,0,0),
        ("crossing",49,250,245,1,2,1,1,0,0),
        ("slow-DSP",49,250,30,0,2,2,1,2,0),
        ("three-delay",49,250,30,0,3,2,1,0,0),
        ("three-pairs",49,250,30,1,3,2,1,0,0),
        ("slow-UART",49,250,30,1,2,1,1000,0,0),
        ("full-TX",150,250,30,0,2,1,1000,0,22),
        ("quiet",0,250,4096,0,2,1,1,0,0),
        ("10k-spacing",100,500,30,0,2,1,1,0,0),
    ]
    count=0
    for name,n,gap,offset,pair,slots,batch,uart,skip,drop in cases:
        path.write_bytes(stream(n,gap,offset,pair))
        baseline=frames(run(ref))
        total=n*(1+pair)
        if sum(k=="E" for k,v in baseline)!=total or sum(k=="S" for k,v in baseline)!=1:
            raise ValueError(name+" synchronous control failed")
        for mode,exe in modes.items():
            repeats=trials if mode=="rtos" else 1
            for t in range(repeats):
                p=run(exe,slots,batch,uart)
                rows=frames(p)
                label=f"{mode} {name} trial {t+1}"
                fields=p.stderr.decode("ascii").split()
                if len(fields)!=8 or fields[0]!="RESULT":
                    raise ValueError(label+" missing diagnostics")
                pulses,miss,cap,tx,events,peak,saved=map(int,fields[1:])
                if (pulses,miss,cap,tx,events,saved)!=(n,skip,0,drop,total,n-skip):
                    raise ValueError(f"{label} got {fields}")
                if skip or drop:
                    flags=12288 if skip else 512
                    if rows!=baseline[:total-drop]+[("F",(flags,peak,drop))]:
                        # NO_WAVE changes classification. Verify every timestamp,
                        # exact terminal fault and absence of published counts.
                        if not skip or len(rows)!=total+1 or rows[-1]!=("F",(flags,peak,0)) or any(
                                k!="E" or v[0]!=baseline[i][1][0] for i,(k,v) in enumerate(rows[:-1])):
                            raise ValueError(f"{label} invalid fault result {rows[-1:]}")
                elif normalized(rows)!=normalized(baseline):
                    raise ValueError(label+" mismatched event or summary payload")
                count+=1
            print(f"{mode:4} {name:12} {repeats} passed  skipped={miss} cap={cap} tx={tx} peak={peak}",flush=True)
    print(f"{count} checks passed including expected faults. No physical timing claim.")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-only",action="store_true")
    parser.add_argument("--trials",type=int,default=2,help="Win32 repeats per case")
    args=parser.parse_args()
    if args.trials<1:parser.error("positive trials required")
    try:
        with tempfile.TemporaryDirectory(prefix="hp_wave_") as folder:
            tmp=Path(folder)
            ref,modes=build(tmp,os.name=="nt" and not args.host_only)
            test(tmp,ref,modes,args.trials)
    except (OSError,ValueError,sp.SubprocessError) as e:
        sys.exit(f"FAIL: {e}")
