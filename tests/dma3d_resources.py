"""Run beside dma3d_waveforms.py from the member1 root. Windows MinGW audit.
Compiles the actual three-task probe, which links three waveform instances
even in its one-slot test. Does not run the probe or change project files.
"""
import subprocess as sp
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import dma3d_waveforms as w

def output(tmp,*cmd):
    return sp.check_output(cmd,cwd=tmp,text=True)

def sections(tmp,obj):
    sizes={}
    for line in output(tmp,"size","-A",obj).splitlines():
        cols=line.split()
        if len(cols)>=2 and cols[0].startswith(".") and cols[1].isdigit():
            sizes[cols[0]]=int(cols[1])
    if not sizes:
        raise ValueError("No sections for "+obj)
    return tuple(sum(n for k,n in sizes.items() if k.startswith(prefix))
                 for prefix in (".data",".bss",".text"))

def audit(tmp, flags, sources):
    # Keep the actual fixture in the object and subtract its exact size once.
    # Check assumptions at compile time before doing any arithmetic.
    with (tmp/"probe.c").open("a") as f:
        f.write("""
_Static_assert(sizeof input==262144,"unexpected test input size");
_Static_assert(sizeof(Pulse)==32 && sizeof(Event)==32,"changed ABI");
_Static_assert(sizeof(StackType_t)==4,"requires a 32-bit Win32 port");
_Static_assert(sizeof stacks==4608 && configMINIMAL_STACK_SIZE==256,"changed stacks");
_Static_assert(sizeof dma==2048 && sizeof tx==4096 && sizeof ring==4096,"changed buffers");
""")
    for n in range(3):
        with (tmp/f"slot{n}.c").open("a") as f:
            f.write('\n_Static_assert(sizeof z+sizeof s==768,"waveform storage changed");\n')
    total=0
    rows={}
    frames=[]
    print("Object                  data      bss  adjusted RW    text")
    for src in sources:
        name=Path(src).stem
        obj=name+".o"
        sp.run(flags+["-fno-common","-fstack-usage","-c",src,"-o",obj],cwd=tmp,check=True)
        data,bss,text=sections(tmp,obj)
        if name=="probe" and bss<262144:
            raise ValueError("fixture not present in BSS")
        rw=data+bss-(262144 if name=="probe" else 0)
        print(f"{name:21} {data:6} {bss:8} {rw:12} {text:7}")
        rows[name]=rw
        total+=rw
        su=tmp/(name+".su")
        for line in su.read_text(errors="replace").splitlines():
            info,size,kind=line.rsplit("\t",2)
            frames.append((int(size),name,info.rsplit(":",1)[-1],kind))
    print("Adjusted object RW including application stacks and kernel:",total)
    print("Difference from 32768 bytes (estimate only):",32768-total)
    print("Three waveform objects including padding:",sum(rows[f"slot{i}"] for i in range(3)))
    print("Application stacks 3 x 1536, idle 1024 bytes, already included.")
    # Compare named additions only. The three-task probe already uses
    # two notification entries and includes its own tick-source state.
    (tmp/"feed_sizes.c").write_text("""
#define HP_REPLAY_BATCH_ACK 1
#include "main.c"
char audit_feed[sizeof feed_stack + sizeof feed_tcb + sizeof feeder +
                sizeof abort_req + sizeof producer_stopped + sizeof cap_seq +
                sizeof cls_seq + sizeof tel_seq + sizeof halves - 4*sizeof(unsigned)];
""")
    sp.run(flags+["-fcommon","-c","feed_sizes.c","-o","feed_sizes.o"],cwd=tmp,check=True)
    marker=[int(line.split()[0],16) for line in output(tmp,"nm","feed_sizes.o").splitlines()
            if len(line.split())==3 and line.split()[1]=="C" and line.split()[2].lstrip("_")=="audit_feed"]
    if len(marker)!=1 or not 1536<marker[0]<2048:
        raise ValueError("Unexpected feed size marker")
    print("Additional named DMA-3C feeder and descriptor storage:",marker[0])
    print("Four-task projection retaining probe state (unlinked):",total+marker[0])
    print("Compiler frames, bytes per function excluding callees")
    for size,name,func,kind in sorted(frames,reverse=True):
        if name in ("tasks","queue","list","port","slot1","slot2"):
            continue
        if size>=80 or func in ("receiver","dsp_task","tx_task","sync_block","service_sync",
                                "classify_batch","estimate","decide","vApplicationTickHook") or kind=="dynamic":
            print(f"{name:18} {func:30} {size:5} {kind}")
    print("Excludes 262144-byte host input only. Includes test bookkeeping.")
    print("Desktop object estimates. No target linker map, flash or stack safety claim.")

def main():
    print("DSP",w.REV,"compiler",sp.check_output(["gcc","-dumpmachine"],text=True).strip())
    with TemporaryDirectory(prefix="hp_audit_") as directory:
        tmp=Path(directory)
        w.build(tmp,True)
        v=w.ROOT/"vendor"
        flags=["gcc","-O2","-std=c11","-I.","-DDSP_EXPERIMENT","-DAUTO_SYNC",
               "-DSHARED_GUARD","-DOVERLAP","-DRTOS","-I"+str(v/"include"),"-I"+str(v/"win")]
        src=["probe.c","slot0.c","slot1.c","slot2.c",*[x+".c" for x in w.UNITS],
             *[v/p for p in ("tasks.c","list.c","queue.c","win/port.c")]]
        audit(tmp,flags,src)
        print("PE sections include the test input and desktop runtime, separate from object totals")
        sp.run(["size","rtos.exe"],check=True,cwd=tmp)
if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,sp.SubprocessError) as exc:
        sys.exit(f"Audit failed: {exc}")
