"""DMA-3H: private C host experiment, run from the member1 root.
Uses dma3d_arm.py, dma3d_waveforms.py and dma_boundaries.py beside this file.
No firmware changes. Register offsets are synthetic. A single virtual clock
advances one sample pair per tick. Consumer costs are zero except explicit
holds. No scheduler, ISR latency, cache model or physical deadline claim.
Only valid finite 12-bit input and idle EOF are in scope.
"""
import sys
sys.dont_write_bytecode=True
import subprocess as sp
import tempfile
from pathlib import Path
import dma3d_arm as arm
import dma_boundaries as d

C=r"""
#include "acquisition.h"
#ifdef OVERLAP
#include "channel_sync.h"
#include "overlap.h"
#endif
#include <assert.h>
#ifdef NDEBUG
#error Assertions must be enabled for the MMIO checks
#endif
#include <stddef.h>
#include <string.h>
static void instrument(Sample);
#define capture instrument
#define main unused_entry
#include "main.c"
#undef main
#undef capture

/* Offsets in the simulated register bank. Flags are latched even if masked.
   HT=first half, TC=second half, TAIL=finite partial transfer, OVR=busy. */
enum {DR=0, NDTR=4, ISR=8, IFCR=12, IER=16, CR=20};
enum {HT=1,TC=2,TAIL=4,OVR=8,ALL=15,EN=1};
static volatile uint32_t reg[6];
static unsigned rd(unsigned addr){
 assert(addr<=CR && !(addr&3) && addr!=IFCR);
 return reg[addr/4];
}
static void wr(unsigned addr,unsigned value){
 switch(addr){
 case IFCR: reg[ISR/4]&=~(value&ALL);break;
 case IER: reg[IER/4]=value&ALL;break;
 case CR: reg[CR/4]=value&EN;break;
 default: assert(0);
 }
}
static void latch(unsigned flags){reg[ISR/4]|=flags;}
static unsigned irq(void){return rd(ISR)&rd(IER);}
static void selftest(void){
 wr(IER,HT);latch(HT|TC);assert(irq()==HT);
 wr(IFCR,0);assert(rd(ISR)==(HT|TC));
 wr(IFCR,HT);assert(!irq() && rd(ISR)==TC);
 wr(IER,ALL);assert(irq()==TC);
 wr(IFCR,HT);assert(irq()==TC);
 latch(OVR);wr(IFCR,TC);assert(irq()==OVR);
 wr(IFCR,OVR);assert(!irq());
}
static Sample input[5000000],chunk[32];
static unsigned n,clock_pair,index_in_half,delay,hold_read,cls_every,tx_every;
static unsigned due,occupancy,collision,chunk_n,ns,ht,tc,tail,acks,handled;
static Sample *dst;
static void reserve(void){
 unsigned i=produced&1u;
 dst=dma_begin(produced);
 if(!dst){
   collision=READ(halves[i].state);
   assert(collision==DMA_READY || collision==DMA_READING);
   latch(OVR);wr(CR,0);return;
 }
 index_in_half=0;
}
static void tick(void){
 assert(rd(CR)==EN && dst && clock_pair<n);
 Sample x=input[clock_pair++];
 assert(x.z<=4095 && x.s<=4095);
 reg[DR/4]=(uint32_t)x.z|((uint32_t)x.s<<16);
 unsigned a=rd(DR);
 dst[index_in_half++]=(Sample){(uint16_t)a,(uint16_t)(a>>16)};
 reg[NDTR/4]--;
 if(index_in_half==HALF || clock_pair==n){
   unsigned flag=index_in_half<HALF?TAIL:((produced&1)?TC:HT);
   if(flag==HT){assert(rd(NDTR)==HALF);ht++;}
   if(flag==TC){assert(!rd(NDTR));tc++;reg[NDTR/4]=2*HALF;}
   if(flag==TAIL)tail++;
   assert(dma_complete(produced,index_in_half));
   latch(flag);
   if(!occupancy++)due=clock_pair+delay;
   if(clock_pair==n)wr(CR,0);
   else reserve(); /* Attempt reuse immediately at the boundary. */
 }
}
static void instrument(Sample x){
 if(hold_read && consumed==hold_read-1){
   hold_read=0;
   assert(READ(halves[consumed%2].state)==DMA_READING);
   while(rd(CR) && !collision)tick();
 }
 if(collision)return;
 assert(ns<n && x.z==input[ns].z && x.s==input[ns].s);
 ns++;capture(x);
#ifdef OVERLAP
 chunk[chunk_n++]=x;
 if(chunk_n==32 || ns==n){service_sync(chunk,chunk_n);chunk_n=0;}
#endif
}
static void classify_pending(void){
 while(out!=READ(in)){
   Pulse src=ring[out%HP_CAPACITY],parts[3];int k=0;
#ifdef OVERLAP
   if(src.s && !src.qc)k=overlap_split(&src,parts);
#endif
   if(!k)parts[k++]=src;
   WRITE(out,out+1);
   for(int i=0;i<k;i++){
     Event e=decide(parts[i]);record_event(e);
     if(put-READ(get)<HP_CAPACITY){tx[put%HP_CAPACITY]=e;WRITE(put,put+1);}
     else txlost++;
   }
 }
}
static void uart_pending(void){
 while(get!=READ(put)){emit(tx[get%HP_CAPACITY]);WRITE(get,get+1);}
}
static void irq_capture(void){
 assert(occupancy && irq() && !collision);
 DmaHalf *h=&halves[consumed%2];
 unsigned bit=h->count<HALF?TAIL:((consumed&1)?TC:HT);
 assert(irq()&bit);
 unsigned before=rd(ISR);wr(IFCR,bit);
 assert(rd(ISR)==(before&~bit));acks++;
 assert(dma_consume(consumed));occupancy--;
 if(collision)return;
 handled++;
 if(occupancy)due=clock_pair;
}
int main(int argc,char **argv){
 if(argc!=7)return 2;
 FILE *fp=fopen(argv[1],"rb");if(!fp)return 3;
 n=(unsigned)fread(input,sizeof(Sample),5000000,fp);
 assert(n && fgetc(fp)==EOF && !ferror(fp));fclose(fp);
 unsigned direct=atoi(argv[2]);
 delay=atoi(argv[3]);hold_read=atoi(argv[4]);cls_every=atoi(argv[5]);tx_every=atoi(argv[6]);
 assert(cls_every && tx_every);
 selftest();
 if(direct){
   for(unsigned j=0;j<n;j++){
     instrument(input[j]);
     if(in!=out){classify_pending();uart_pending();}
   }
   clock_pair=n;
 }else{
   reg[NDTR/4]=2*HALF;wr(CR,EN);reserve();
   while(rd(CR) || occupancy){
     if(rd(CR))tick();
     if(collision)break;
     if(irq() && (clock_pair>=due || !rd(CR))){
       irq_capture();
       if(collision)break;
       /* Deliberately separate from acquisition. No DSP or UART credit
          is ever required for the next ADC transfer. */
       if(!(handled%cls_every))classify_pending();
       if(!(handled%tx_every))uart_pending();
     }
   }
   if(collision){
     assert(irq()&OVR);assert(!rd(CR));
     unsigned old=rd(ISR);wr(IFCR,OVR);assert(rd(ISR)==(old&~OVR));
     fprintf(stderr,"OVR %u %s %u %u\n",clock_pair,
             collision==DMA_READY?"READY":"READING",old,ns);
     return 8; /* test-only signal, suppress all final counts */
   }
   assert(!rd(ISR) && !occupancy && !rd(CR) && produced==consumed);
   assert(acks==ht+tc+tail && acks==handled);
   assert(rd(NDTR)==512-(n%512));
   for(int i=0;i<2;i++)assert(READ(halves[i].state)==DMA_FREE);
 }
 classify_pending();uart_pending();
 assert(ns==n && clock_pair==n && !active && get==put && in==out);
 unsigned skips=0;
#ifdef OVERLAP
 skips=overlap_skipped();
#endif
 fprintf(stderr,"END %u %u %u %u %u %u %u %u %u\n",ns,ht,tc,tail,acks,lost,txlost,skips,peak);
 summary(fault,peak,lost+txlost);
 return (lost||txlost||skips)?1:0;
}
"""

def build(tmp,adaptive):
    tmp.mkdir()
    fw=Path("firmware")
    if adaptive:
        arm.stage(tmp)
        units=arm.w.UNITS+["slot0","slot1","slot2","adapter"]
        flags=["-DDSP_EXPERIMENT","-DAUTO_SYNC","-DSHARED_GUARD","-DOVERLAP"]
    else:
        units="acquisition calibration classifier statistics anomaly ring_buffer dsp uart".split()
        for name in [x+".c" for x in units]+["acquisition.h","dsp.h","fixed_point.h"]:
            (tmp/name).write_bytes((fw/name).read_bytes())
        flags=[]
    (tmp/"main.c").write_bytes((fw/"main.c").read_bytes())
    (tmp/"mmio.c").write_text(C,encoding="ascii")
    sp.run(["gcc","-std=c11","-O2","-I.",*flags,"mmio.c",*[x+".c" for x in units],
            "-o","mmio.exe"],cwd=tmp,check=True)
    return tmp/"mmio.exe"

def check(ok,msg):
    if not ok:raise ValueError(msg)

def normal(rows):
    return [(k,v[:1]+v[2:] if k=="S" else v) for k,v in rows]

def cases():
    # name, pairs, spacing, onset, doublet, IRQ delay (pairs), hold read
    # (one-based half), classify every N halves, TX every N, expected outcome
    for n in (1,255,256,257,511,512,513,4096,4097):
        yield f"quiet-{n}",n,0,0,0,0,0,1,1,"ok"
    for n in (256,512,4096):
        yield f"cross-{n}",n+80,10000,n-10,0,0,0,1,1,"ok"
    yield "10k-1s",5000000,500,30,0,0,0,1,1,"ok"
    yield "20k-100ms",500000,250,30,0,0,0,1,1,"ok"
    yield "doublet",500000,250,30,1,0,0,1,1,"ok"
    yield "late-safe",12288,250,30,0,255,0,1,1,"ok"
    yield "two-pending-EOF",512,250,30,0,256,0,1,1,"ok"
    yield "DSP-2",12288,250,30,0,0,0,2,1,"ok"
    yield "DSP-3",12288,250,30,0,0,0,3,1,"three"
    yield "DSP-16",12288,250,30,0,0,0,16,1,"wave"
    yield "UART-held",12288,250,30,1,0,0,1,999,"ok"
    yield "TX-full",37500,250,30,0,0,0,1,999,"tx"
    yield "capture-full",37500,250,30,0,0,0,999,999,"cap"
    for n in (513,769):
        yield f"hold-{n}",n,0,0,0,0,(n-1)//256-1,1,1,"reading"
    yield "late-busy",513,0,0,0,256,0,1,1,"ready"

def run(tmp,adaptive):
    exe=build(tmp,adaptive)
    data=tmp/"pairs.bin"
    def call(*args):
        p=sp.run([exe,data,*map(str,args)],capture_output=True,timeout=60)
        return p.returncode,d.decode(p.stdout),p.stderr.decode(errors="replace").strip()
    count=0
    print("END: pairs HT TC tail ack capture_loss TX_loss skipped peak. OVR: pair state status captured")
    for name,n,gap,start,pair,delay,hold,cls,tx,outcome in cases():
        starts=tuple(range(start,n-31,gap)) if gap else ()
        b=bytearray(d.QUIET*n)
        if starts:
            pulse=arm.w.stream(1,gap,0,pair)[:4*(30 if pair else 20)]
            for t in starts:b[t*4:t*4+len(pulse)]=pulse
        data.write_bytes(b)
        rc,base,msg=call(1,0,0,1,1)
        expected=len(starts)*(2 if adaptive and pair else 1)
        check(rc==0 and sum(k=="S" for k,v in base)==1 and sum(k=="E" for k,v in base)==expected,
              f"{name}: invalid direct control {rc} {msg}")
        rc,rows,msg=call(0,delay,hold,cls,tx)
        if outcome in ("ready","reading"):
            t=n-1
            old=11 if outcome=="ready" else (8+(2 if t==512 else 1))
            check(rc==8 and not rows and msg==f"OVR {t} {outcome.upper()} {old} {0 if t==512 else 256}",
                  f"{name} {rc} {msg}")
        else:
            check(msg.startswith("END "),f"{name} {rc} {msg}")
            ns,ht,tc,tail,acks,lost,txlost,skip,peak=map(int,msg.split()[1:])
            full=n//256
            check((ns,ht,tc,tail,acks)==(n,(full+1)//2,full//2,int(n%256!=0),(n+255)//256),
                  f"{name}: transfer mismatch {msg}")
            cap=22 if outcome=="cap" else 0
            tl=22 if outcome=="tx" else 0
            missing=({"wave":40,"cap":125,"three":2}.get(outcome,0) if adaptive else 0)
            check((lost,txlost,skip)==(cap,tl,missing),f"{name}: loss mismatch {msg}")
            if cap or tl or missing:
                flags=(512 if cap+tl else 0)|(12288 if missing else 0)
                check(rc==1 and rows[-1:]==[("F",(flags,peak,cap+tl))] and
                      len(rows)==expected-cap-tl+1,f"{name} bad fault {rows[-1:]} {msg}")
                if outcome=="three":
                    check([v[0] for k,v in rows[:-1] if v[1]==0]==[1529,3029],"unexpected missing-wave event IDs")
                for i,row in enumerate(rows[:-1]):
                    check(row[0]=="E" and row[1][0]==base[i][1][0],f"{name} bad timestamp {i}")
                    if not missing:check(row==base[i],f"{name} changed payload {i}")
            else:
                check(rc==0 and normal(rows)==normal(base),f"{name} mismatch {rc} {msg}")
        count+=1
        if not name.startswith(("quiet","cross")):print(f"{name:16} {msg}",flush=True)
    print(tmp.name,count,"checks passed including intended fault cases")
    return count

if __name__=="__main__":
    try:
        with tempfile.TemporaryDirectory(prefix="hp_mmio_") as folder:
            root=Path(folder)
            total=run(root/"reference",False)+run(root/"adaptive",True)
            print(total,"checks passed. Deterministic register model only.")
    except (ValueError,OSError,sp.SubprocessError) as e:sys.exit(f"FAIL: {e}")
