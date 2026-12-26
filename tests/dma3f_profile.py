"""Dynamic Thumb profiling of DSP functions. Place beside dma3d_arm.py and
dma3d_waveforms.py. Run from member1 root. Needs unicorn and pyelftools.
Default: short input windows, not a sustained throughput or cycle test.
No FreeRTOS, interrupts, DMA timing, statistics, TX or physical UART.
Each ARM build must match its own native C control byte-for-byte.
"""
import argparse
from collections import Counter
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile
sys.dont_write_bytecode=True
import dma3d_arm as audit
import unicorn as uc
import unicorn.arm_const as ar
from elftools.elf.elffile import ELFFile

LINK="""ENTRY(step32)
SECTIONS {
 . = 0x10000;
 .text : { *(.text*) *(.rodata*) }
 .ARM.exidx : { *(.ARM.exidx*) }
 . = 0x20000000;
 .data : { *(.data*) }
 .bss : { *(.bss*) *(COMMON) }
}
"""
C=r"""
#include "acquisition.h"
#ifdef OVERLAP
#include "overlap.h"
#include "channel_sync.h"
#endif
_Static_assert(sizeof(Event)==32 && sizeof(Sample)==4,"unexpected ABI");
Sample samples[256];
Pulse parts[3];
Event events[32];
unsigned meta[8],idx;
void step32(unsigned i){
 for(unsigned j=i;j<i+32;j++)capture(samples[j]);
}
void sync32(unsigned i){
#ifdef OVERLAP
 service_sync(samples+i,32);
#endif
}
void take(void){
 Pulse src=ring[out%HP_CAPACITY];
 int n=0;
#ifdef OVERLAP
 if(src.s && !src.qc)n=overlap_split(&src,parts);
#endif
 if(!n){parts[0]=src;n=1;}
 WRITE(out,out+1);
 meta[0]=n;
}
void classify_one(unsigned i){
 if(idx>=32)abort();
 events[idx++]=decide(parts[i]);
}
void report(void){
 meta[0]=idx;meta[1]=in;meta[2]=out;meta[3]=peak;meta[4]=lost;
 meta[5]=fault;meta[6]=active;
#ifdef OVERLAP
 meta[7]=overlap_skipped();
#endif
 idx=0;
}
#ifdef NATIVE
int main(int argc,char **argv){
 if(argc!=3)return 1;
 FILE *f=fopen(argv[1],"rb"),*g=fopen(argv[2],"wb");
 if(!f || !g)return 2;
 while(fread(samples,sizeof samples,1,f)==1){
   for(unsigned i=0;i<256;i+=32){step32(i);sync32(i);}
   while(out!=in){take();for(unsigned i=0;i<meta[0];i++)classify_one(i);}
   report();
   if(fwrite(meta,sizeof meta,1,g)!=1 || fwrite(events,32,meta[0],g)!=meta[0])return 3;
 }
 return ferror(f)||fclose(g);
}
#else
int raise(int signal){(void)signal;__builtin_trap();}
void abort(void){__builtin_trap();}
void exit(int code){(void)code;__builtin_trap();}
#endif
"""

def stage(folder,adaptive):
    if adaptive:
        audit.stage(folder)
        names="adaptive_dsp calibration classifier anomaly ring_buffer channel_sync dsp adapter slot0 slot1 slot2".split()
        flags=["-DDSP_EXPERIMENT","-DAUTO_SYNC","-DSHARED_GUARD","-DOVERLAP"]
    else:
        names="acquisition calibration classifier anomaly ring_buffer dsp".split()
        for f in [s+".c" for s in names]+["acquisition.h","dsp.h","fixed_point.h"]:
            (folder/f).write_bytes((Path("firmware")/f).read_bytes())
        flags=[]
    (folder/"driver.c").write_text(C,encoding="ascii")
    (folder/"link.ld").write_text(LINK,encoding="ascii")
    args=["-O2","-std=c11","-fno-common","-I.",*flags,"driver.c",*[s+".c" for s in names]]
    sp.run(["gcc","-DNATIVE",*args,"-o","native.exe"],cwd=folder,check=True)
    return args

def compile_arm(folder,args,cpu):
    sp.run(["arm-none-eabi-gcc","-mcpu="+cpu,"-mthumb","-mfloat-abi=soft",*args,
            "-nostdlib","-Tlink.ld","-Wl,--start-group","-lgcc","-lc","-Wl,--end-group",
            "-o","profile.elf"],cwd=folder,check=True)

def fixtures(halves):
    for name,gap,kind in [("quiet",0,0),("10k",500,0),("20k",250,0),
                          ("doublet",250,1),("step40",250,2)]:
        data=bytearray()
        n=halves*256
        for i in range(n):
            z=s=512
            if kind==2 and i>=n//2:z+=40
            if gap and i>=30:
                j=(i-30)%gap
                if i-j+32<=n:
                    if kind==1:
                        a,b=max(0,8-abs(j-7)),max(0,8-abs(j-21))
                        z+=80*(a+b);s+=50*a+90*b
                    elif j<20:z+=1440;s+=936
            data+=struct.pack("<HH",z,s)
        yield name,data

def native(folder,data):
    (folder/"input.bin").write_bytes(data)
    sp.run([str(folder/"native.exe"),"input.bin","expected.bin"],cwd=folder,check=True,timeout=30)
    return (folder/"expected.bin").read_bytes()

class Machine:
    def __init__(self,folder,cpu):
        u=self.u=uc.Uc(uc.UC_ARCH_ARM,uc.UC_MODE_THUMB|uc.UC_MODE_MCLASS)
        u.ctl_set_cpu_model(ar.UC_CPU_ARM_CORTEX_M4 if cpu=="cortex-m4" else ar.UC_CPU_ARM_CORTEX_M7)
        u.mem_map(0x10000,0x100000)
        u.mem_map(0x20000000,0x20000)
        with (folder/"profile.elf").open("rb") as f:
            elf=ELFFile(f)
            if elf["e_machine"]!="EM_ARM":raise ValueError("Expected ARM ELF")
            for seg in elf.iter_segments():
                if seg["p_type"]=="PT_LOAD" and seg["p_filesz"]:
                    u.mem_write(seg["p_vaddr"],seg.data())
            self.addr={s.name:s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()
                       if s.name and s["st_shndx"]!="SHN_UNDEF"}
        self.visits=Counter()
        self.count=0
        u.hook_add(uc.UC_HOOK_CODE,self.hook)

    def hook(self,u,pc,size,user):
        self.count+=1
        self.visits[pc]+=1

    def call(self,name,arg=0):
        u=self.u
        u.reg_write(ar.UC_ARM_REG_SP,0x2001fff0)
        u.reg_write(ar.UC_ARM_REG_LR,0x100001)
        u.reg_write(ar.UC_ARM_REG_R0,arg)
        before=self.count
        try:
            u.emu_start(self.addr[name]|1,0x100000,count=1000000)
        except uc.UcError as e:
            raise ValueError(f"{name} PC={u.reg_read(ar.UC_ARM_REG_PC):#x}: {e}") from e
        if u.reg_read(ar.UC_ARM_REG_PC)!=0x100000 or self.count==before:
            raise ValueError(name+" did not return normally")
        return self.count-before

    def word(self,name):
        return int.from_bytes(self.u.mem_read(self.addr[name],4),"little")

    def run(self,data,expected):
        off=0
        caps=[];syncs=[];takes=[];decisions=[];totals=[];events=0
        for h in range(len(data)//1024):
            self.u.mem_write(self.addr["samples"],bytes(data[h*1024:(h+1)*1024]))
            cap=sync=0
            for i in range(0,256,32):
                cap+=self.call("step32",i)
                if "service_sync" in self.addr:sync+=self.call("sync32",i)
            caps.append(cap);syncs.append(sync);totals.append(cap+sync)
            while self.word("out")!=self.word("in"):
                takes.append(self.call("take"))
                k=self.word("meta")
                if not 1<=k<=3:raise ValueError("invalid split count")
                for j in range(k):decisions.append(self.call("classify_one",j))
            self.call("report")
            raw=bytes(self.u.mem_read(self.addr["meta"],32))
            n,ins,outs,peak,lost,fault,active,skip=struct.unpack("<8I",raw)
            if n>32:raise ValueError("invalid event count")
            if n:raw+=bytes(self.u.mem_read(self.addr["events"],n*32))
            if raw!=expected[off:off+len(raw)]:
                raise ValueError(f"native mismatch at half {h}: {raw[:32].hex()} vs {expected[off:off+32].hex()}")
            events+=n;off+=len(raw)
        if off!=len(expected):raise ValueError("native result has extra data")
        def entries(name):return self.visits[self.addr[name]&~1] if name in self.addr else 0
        if entries("capture")!=len(data)//4 or entries("decide")!=events:
            raise ValueError("Instruction hook entry check failed")
        return (events,sum(caps)/(len(data)//4),max(caps),max(syncs),max(totals),
                max(takes,default=0),max(decisions,default=0),entries("__aeabi_ldivmod"),
                lost,skip,active,fault)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--halves",type=int,default=8,help="256 pairs each, default 8")
    ap.add_argument("--cpu",choices=["m4","m7","both"],default="both")
    opt=ap.parse_args()
    if not 4<=opt.halves<=512:ap.error("halves must be 4..512")
    print("Native",sp.check_output(["gcc","--version"],text=True).splitlines()[0])
    print("Emulator",uc.__version__)
    print("DSP",audit.w.REV,"Unicorn",uc.__version__,"halves",opt.halves)
    print("Emulated instruction hooks, wrappers included. No cycle, WCET or throughput claim.")
    for adaptive in (False,True):
        with tempfile.TemporaryDirectory(prefix="hp_dyn_") as tmp:
            folder=Path(tmp)
            args=stage(folder,adaptive)
            cases=[(name,d,native(folder,d)) for name,d in fixtures(opt.halves)]
            for cpu in (["m4","m7"] if opt.cpu=="both" else [opt.cpu]):
                cpu="cortex-"+cpu
                print(cpu,"adaptive" if adaptive else "reference",flush=True)
                compile_arm(folder,args,cpu)
                print("case       E cap/pair capMax syncMax sumMax takeMax decideMax div64 lost skip active fault")
                for name,data,expected in cases:
                    result=Machine(folder,cpu).run(data,expected)
                    print(f"{name:8} {result[0]:3} {result[1]:8.1f}",*result[2:],flush=True)
    print("ARM/native event bytes and half status match within each variant. Review event counts separately.")

if __name__=="__main__":
    try:main()
    except (sp.SubprocessError,ValueError,OSError,uc.UcError) as exc:sys.exit(f"FAIL: {exc}")
