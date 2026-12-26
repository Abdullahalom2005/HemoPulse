"""Static Thumb code audit for the pinned DMA-3D modules, no project edits.
Run from the member1 root beside dma3d_arm.py and dma3d_waveforms.py.
--save writes a unique diagnostics folder in build/. No external packages.
"""
import argparse
from collections import Counter, deque
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import dma3d_arm as arm

HEAD = re.compile(r"^\s*([\da-f]+) <([^>]+)>:$",re.I)
INS = re.compile(r"^\s*([\da-f]+):\s+([\da-f]{4})(?:\s+([\da-f]{4})(?=\s))?\s+([a-z][\w.]*)\s*(.*)$",re.I)
REL = re.compile(r"^\s*([\da-f]+):\s+(R_ARM_\w+)\s+(\S+)",re.I)
BR = re.compile(r"b(eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le|al)?$")
HELPER = re.compile(r"^(__aeabi_[ul]*i?div(mod)?|__u?(div|mod)di3)$")
# Include long signed and unsigned AEABI divide-and-remainder symbols.
def isdiv(s):
    return s in ("__aeabi_ldivmod","__aeabi_uldivmod") or bool(HELPER.fullmatch(s))

def parse(s):
    functions = []
    cur = None
    for line in s.splitlines():
        if line.startswith("Disassembly of section"):
            cur=None
        h=HEAD.match(line)
        if h:
            cur=(h[2],int(h[1],16),{}, {})
            functions.append(cur)
            continue
        if cur is None:
            continue
        r=REL.match(line)
        if r:
            if "CALL" in r[2] or "JUMP" in r[2]:
                cur[3][int(r[1],16)] = r[3].split("+")[0]
            continue
        m=INS.match(line)
        if m:
            pc=int(m[1],16)
            op=m[4].lower().split(".")[0]
            cur[2][pc]=(op,m[5].split("@")[0].split(";")[0].strip(),pc+(4 if m[3] else 2))
    return functions

def target(operand):
    m=re.match(r"(?:0x)?([0-9a-f]+)\b",operand.rsplit(",",1)[-1].strip(),re.I)
    return int(m[1],16) if m else None

def path(fn):
    # Shortest local route to a possible exit or unmodelled transfer.
    # Ignore callee bodies. Permit both sides of conditional branches, even
    # infeasible conditions. Charge zero for IT-controlled instructions.
    name,start,code,rel=fn
    if start not in code:
        raise ValueError("Cannot read entry of "+name)
    optional=set()
    for pc,(op,arg,nxt) in code.items():
        if re.fullmatch("it[te]{0,3}",op):
            for _ in range(len(op)-1):
                if nxt not in code:break
                optional.add(nxt)
                nxt=code[nxt][2]
    todo=deque([(start,0)])
    seen={}
    best=(sys.maxsize,"")
    while todo:
        pc,cost=todo.popleft()
        if seen.get(pc,sys.maxsize)<=cost:continue
        seen[pc]=cost
        if pc not in code:
            best=min(best,(cost,"gap"))
            continue
        op,arg,nxt=code[pc]
        cost+=int(pc not in optional)
        if op in ("bl","blx"):
            todo.append((nxt,cost))
        elif BR.fullmatch(op) or op in ("cbz","cbnz"):
            dest=target(arg)
            if pc in rel or dest not in code:
                best=min(best,(cost,"external branch"))
            else:
                todo.append((dest,cost))
            if op not in ("b","bal") or pc in optional:
                todo.append((nxt,cost))
        elif (op.startswith(("bx","tbb","tbh","udf","bkpt")) or
              (re.search(r"\bpc\b",arg) and (op.startswith(("pop","ldm")) or arg.startswith("pc,")))):
            best=min(best,(cost,"return/indirect"))
            if pc in optional:todo.append((nxt,cost))
        else:
            todo.append((nxt,cost))
    if best[0]==sys.maxsize: return None,"unresolved"
    return best

def calls(fn):
    name,start,code,rel=fn
    result=Counter()
    for pc,(op,arg,nxt) in code.items():
        if pc in rel:
            result[rel[pc]]+=1
        elif op in ("bl","blx") or (BR.fullmatch(op) and target(arg) not in code):
            m=re.search(r"<([^>]+)>",arg)
            result[m[1] if m else "indirect"]+=1
    return result

def selftest():
    f=parse("""00000000 <probe>:
   0: b510        push {r4, lr}
   2: 2800        cmp r0, #0
   4: d002        beq.n c <probe+0xc>
   6: f7ff fffe   bl 0 <probe>
            6: R_ARM_THM_CALL __aeabi_ldivmod
   a: bf00        nop
   c: bd10        pop {r4, pc}
   e: 0000        .short 0x0000
""")[0]
    if len(f[2])!=6 or path(f)[0]!=4 or calls(f)!=Counter(__aeabi_ldivmod=1):
        raise ValueError("objdump parser self-test failed")

def analyze(tmp,cpu,tools,save):
    def read(tool,*args):
        return subprocess.check_output([tools[tool],*args],cwd=tmp,text=True,errors="replace")
    flags=["-mcpu="+cpu,"-mthumb","-mfloat-abi=soft","-O2","-std=c11","-fno-common",
           "-fstack-usage","-I.","-DDSP_EXPERIMENT","-DAUTO_SYNC","-DSHARED_GUARD","-DOVERLAP"]
    print("\n"+cpu," ".join(flags))
    allfn=[]
    raw=[]
    for unit in arm.w.UNITS+["slot0","slot1","slot2","adapter"]:
        obj=unit+".o"
        read("gcc",*flags,"-c",unit+".c","-o",obj)
        if "architecture: arm" not in read("objdump","-f",obj):
            raise ValueError("Non-ARM object")
        s=read("objdump","-dr",obj)
        raw.append(s)
        for f in parse(s):
            if f[2]:allfn.append((unit,f))
    if save:
        (save/(cpu+".txt")).write_text("\n".join(raw),encoding="utf-8")
    names={f[0] for u,f in allfn}
    required={"capture","decide","features","volume","area_q16","sync_block","overlap_split"}
    if required-names:raise ValueError("Missing symbols "+str(required-names))
    print("unit:function                       static  mem  div  local-min  direct targets (sites)")
    cap=None
    divsites=[]
    lines=[]
    for unit,f in allfn:
        name,_,code,rel=f
        label=unit+":"+name
        c=calls(f)
        div=sum(op in ("udiv","sdiv") for op,_,_ in code.values())
        for dest,num in c.items():
            if isdiv(dest):divsites.append(f"{label} -> {dest} x{num}")
        if div:divsites.append(f"{label} -> SDIV/UDIV x{div}")
        mem=sum(op.startswith(("ldr","str","ldm","stm","push","pop")) for op,_,_ in code.values())
        low,why=path(f)
        if name=="capture":cap=(low,why)
        targets=" ".join(k+(f"*{v}" if v>1 else "") for k,v in c.items())
        line=f"{label:35} {len(code):5} {mem:4} {div:4} {str(low):>9}  {targets}"
        lines.append(line+" ["+why+"]")
        if unit not in ("slot1","slot2") and (unit!="adapter" or name=="overlap_split"):
            print(line)
    if save:
        (save/(cpu+"-summary.txt")).write_text("\n".join(lines+divsites),encoding="utf-8")
    print("Division sites:",", ".join(divsites) or "none identified")
    expected=set()
    for s in raw:
        expected.update(x for x in re.findall(r"R_ARM_\w+\s+(__\w+)",s) if isdiv(x))
    found={k for _,f in allfn for k in calls(f) if isdiv(k)}
    if expected-found:raise ValueError("Unmapped division relocations: "+str(expected-found))
    low,why=cap
    print("capture local-min:",low,"end:",why)
    if low and why!="gap":
        print("Optimistic local instruction proxy per 256 pairs:",256*low,
              "excluding calls' bodies and synchronization.")
        print("At hypothetical 1 and 2 instructions/cycle:",256*low,"and",128*low,
              "cycles vs 4096 available at 80 MHz.")
    else:
        print("Inspect capture disassembly manually. No proxy calculated.")
    print("No dynamic execution, latency, WCET or deadline pass/fail inferred.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin",type=Path)
    parser.add_argument("--save",action="store_true")
    args=parser.parse_args()
    selftest()
    tools={}
    for t in ("gcc","objdump"):
        name="arm-none-eabi-"+t
        s=shutil.which(name,path=str(args.bin.resolve()) if args.bin else None)
        if not s:raise ValueError("Missing "+name)
        tools[t]=str(Path(s).resolve())
    print(subprocess.check_output([tools["gcc"],"--version"],text=True).splitlines()[0])
    print("DSP",arm.w.REV)
    print("Static = instruction sites. mem = load/store sites. div = hardware divide sites.")
    print("local-min = shortest modeled local path, skipping called bodies and IT slots.")
    print("Paths can be infeasible or end early at indirect branches. Units are instructions.")
    print("Only slot0 shown for the three copies. 15 us = 1200 cycles at 80 MHz.")
    save=None
    if args.save:
        Path("build").mkdir(exist_ok=True)
        save=Path(tempfile.mkdtemp(dir="build",prefix="arm_cost_")).resolve()
        print("Listings:",save)
    with tempfile.TemporaryDirectory(prefix="hp_cost_") as directory:
        tmp=Path(directory)
        arm.stage(tmp)
        for cpu in ("cortex-m4","cortex-m7"):
            analyze(tmp,cpu,tools,save)
if __name__=="__main__":
    try:main()
    except (ValueError,OSError,subprocess.SubprocessError) as e:sys.exit(f"FAIL: {e}")
