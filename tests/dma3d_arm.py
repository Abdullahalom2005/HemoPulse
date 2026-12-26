"""Compile-only ARM audit. Place beside dma3d_waveforms.py, run from member1.
Reads pinned DSP sources with git show. No project writes or checkouts.
Builds relocatable ARM modules, not an executable, board image or timing test.
"""
from pathlib import Path
import argparse, re, shutil, subprocess as sp, sys, tempfile
sys.dont_write_bytecode=True
import dma3d_waveforms as w

ABI = r"""
#include "acquisition.h"
#include "channel_sync.h"
#include "overlap.h"
#include <stddef.h>
#define SIZE(t,n) _Static_assert(sizeof(t)==n,#t)
#define FIELD(t,f,n) _Static_assert(offsetof(t,f)==n,#f)
SIZE(Sample,4); SIZE(Pulse,32); SIZE(Event,32); SIZE(Stats,2128);
FIELD(Pulse,qc,6); FIELD(Pulse,sum,24); FIELD(Event,confidence,28); FIELD(Event,qc,30);
SIZE(Pulse[HP_CAPACITY],4096); SIZE(Event[HP_CAPACITY],4096);
"""

def stage(tmp):
    for name in [s+".c" for s in w.UNITS+["overlap"]]+[s+".h" for s in w.HEADERS]:
        data=sp.check_output(["git","show",w.REV+":firmware/"+name])
        (tmp/name).write_bytes(data)
    for i in "012":
        (tmp/f"slot{i}.c").write_text(w.SLOT.replace("@",i),encoding="ascii")
    start=w.PROBE.index("#define DECL(i)")
    end=w.PROBE.index("static void owner_check",start)
    wrapper=w.PROBE[start:end]
    if wrapper.count("unsigned slots,wr")!=1:
        raise ValueError("Unexpected DMA-3D wrapper version")
    wrapper=wrapper.replace("unsigned slots,wr","unsigned slots=3,wr")
    (tmp/"adapter.c").write_text(ABI+wrapper,encoding="ascii")

def scan(dis,undefined):
    bad=[]
    for line in dis.splitlines():
        m=re.match(r"^\s*[0-9a-fA-F]+:\s+([a-zA-Z][\w.]*)",line)
        if m and m[1].lower().startswith(("v","fld","fst","fadd","fsub","fmul","fdiv")):
            bad.append(line.strip())
    for sym in undefined:
        if re.search(r"^__aeabi_(?:[df]|[ui]?l?2[fd]|u?[il]2[fd])|^__(?:float|fix|extend|trunc)|^__\w+(?:sf|df)[23]$",sym):
            bad.append(sym)
    return bad

def audit(tmp,cpu,tools):
    def read(tool,*args):
        return sp.check_output([tools[tool],*args],cwd=tmp,text=True)
    flags=["-mcpu="+cpu,"-mthumb","-mfloat-abi=soft","-O2","-std=c11","-fno-common",
           "-fstack-usage","-I.","-DDSP_EXPERIMENT","-DAUTO_SYNC","-DSHARED_GUARD","-DOVERLAP"]
    print("\n",cpu," ".join(flags),flush=True)
    units=w.UNITS+["slot0","slot1","slot2","adapter"]
    frames=[]
    for name in units:
        read("gcc",*flags,"-c",name+".c","-o",name+".o")
        for row in (tmp/(name+".su")).read_text(errors="replace").splitlines():
            info,size,kind=row.rsplit("\t",2)
            frames.append((int(size),name,info.rsplit(":",1)[-1],kind))
    read("ld","-r","-o","modules.o",*[name+".o" for name in units])
    hdr=read("objdump","-f","modules.o")
    if "architecture: arm" not in hdr:
        raise ValueError("Wrong target architecture")
    print(read("size","modules.o","slot0.o","adaptive_dsp.o","channel_sync.o","classifier.o").strip())
    text,data,bss=map(int,read("size","modules.o").splitlines()[-1].split()[:3])
    rw=data+bss
    # Includes capture ring and Stats already. Add TX, DMA and assumed stacks once.
    modeled=rw+4096+2048+3*384*4+256*4
    print("Module RW",rw," text + initialized data",text+data)
    print("With TX, DMA, 3 app stacks and idle stack:",modeled,
          " remaining before unmeasured costs:",32768-modeled)
    print("No kernel, port, main/task code, RTOS controls, ISR stack, startup, libraries or final link padding.")
    print("Individual function frames excluding callees")
    for n,unit,func,kind in sorted(frames,reverse=True):
        if unit not in ("slot1","slot2") and (n>=64 or "dynamic" in kind or
               func in ("capture","decide","features","sync_block","service_sync","record_event")):
            print(f"{unit:16} {func:30} {n:5} {kind}")
    symbols=read("nm","-u","modules.o")
    undefined=[line.split()[-1] for line in symbols.splitlines() if line.strip()]
    print("Unresolved:",", ".join(undefined) or "none")
    dis=read("objdump","-d","--no-show-raw-insn","modules.o")
    if "<decide>:" not in dis or "<capture>:" not in dis:
        raise ValueError("Incomplete disassembly")
    bad=scan(dis,undefined)
    print("FP candidates in compiled modules:",len(bad))
    for item in bad[:20]:print(item)
    return bool(bad)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin",type=Path,help="directory with arm-none-eabi-gcc.exe")
    args=parser.parse_args()
    tools={}
    for name in ("gcc","ld","size","objdump","nm"):
        tool="arm-none-eabi-"+name
        path=shutil.which(tool,path=str(args.bin.resolve()) if args.bin else None)
        if not path:raise ValueError("Missing "+tool+". Set --bin to the Arm GNU toolchain bin folder.")
        tools[name]=str(Path(path).resolve())
    print(sp.check_output([tools["gcc"],"--version"],text=True).splitlines()[0])
    print("DSP",w.REV,"three private waveform copies; duplicate code included")
    with tempfile.TemporaryDirectory(prefix="hp_arm_") as directory:
        tmp=Path(directory)
        stage(tmp)
        results=[audit(tmp,cpu,tools) for cpu in ("cortex-m4","cortex-m7")]
    print("80 MHz example only: 1200 cycles/classification, 4096 cycles/half. Cycles not measured.")
    return int(any(results))

if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,sp.SubprocessError) as e:
        sys.exit(f"Audit failed: {e}")
