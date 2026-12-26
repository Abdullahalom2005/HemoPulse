"""Compile and run the actual opt-in Win32 replay. Run from the repo root:
python -B tests/dma3c_integration.py [--quick]
Requires MinGW gcc, size and nm. Builds are temporary. Seven fault cases use a separate instrumented copy.
A finite replay can wait for telemetry. These checks make no DMA timing claim.
"""
import argparse
from pathlib import Path
import random
import subprocess as sp
from tempfile import TemporaryDirectory
import sys
import time
import dma_boundaries as d
import input_integrity as integrity
import dma_cadence as cadence

FW = d.ROOT/"firmware"
def layout(tmp, label, entry, flags):
    # Isolate unlinked size markers from the executable. nm COMMON values are
    # byte counts. Include all four/five TCBs and the idle stack once.
    groups = {
        "buffers_stats": "sizeof dma + sizeof ring + sizeof tx + sizeof stats",
        "stacks": "sizeof stacks + configMINIMAL_STACK_SIZE*sizeof(StackType_t)",
        "controls": "sizeof control + sizeof(StaticTask_t)",
        "ownership": "sizeof halves + sizeof produced + sizeof consumed",
        "task_handles": "sizeof capture_task + sizeof classify + sizeof telemetry",
    }
    if label == "replay":
        groups["stacks"] += " + sizeof feed_stack"
        groups["controls"] += " + sizeof feed_tcb"
        groups["task_handles"] += " + sizeof feeder"
        groups["replay_state"] = " + ".join("sizeof "+x for x in (
            "abort_req","producer_stopped","cap_seq","cls_seq","tel_seq"))
    src=tmp/(label+"_layout.c")
    obj=src.with_suffix(".o")
    markers="".join(f"unsigned char hp_bytes_{k}[{v}];\n" for k,v in groups.items())
    src.write_text(entry.read_text(encoding="utf-8")+"\n"+markers,encoding="utf-8")
    sp.run([*flags,"-fcommon","-c",src,"-o",obj],cwd=d.ROOT,check=True)
    sizes={}
    for line in sp.check_output(["nm",obj],text=True).splitlines():
        fields=line.split()
        if len(fields)==3 and fields[1]=="C" and fields[2].lstrip("_").startswith("hp_bytes_"):
            sizes[fields[2].split("hp_bytes_",1)[1]]=int(fields[0],16)
    if sizes.keys()!=groups.keys():
        raise ValueError(f"{label}: missing size markers {groups.keys()-sizes.keys()}")
    return sizes


def fault_source(tmp):
    """Instrument a temporary copy only. Fail closed if any anchor changes."""
    s=(FW/"main.c").read_text(encoding="utf-8")
    def replace(old,new):
        nonlocal s
        if s.count(old)!=1:
            raise ValueError("fault injection anchor changed: "+old)
        s=s.replace(old,new)
    replace("static unsigned abort_req,producer_stopped,cap_seq,cls_seq,tel_seq;",r"""
static unsigned abort_req,producer_stopped,cap_seq,cls_seq,tel_seq,probe,seed,stale;
static size_t probe_read(void *dst,size_t n){
 if(probe==6)return 0; /* neither EOF nor error */
 if(probe==5 && n>400)n=400;
 return fread(dst,1,n,stdin);
}""")
    replace("if(argc!=2)return 2;", """if(argc!=3)return 2;
 probe=(unsigned)atoi(argv[2]);
 seed=probe==4 ? UINT_MAX-1u:0;
 cap_seq=cls_seq=tel_seq=seed;""")
    replace("unsigned expected=0;", "unsigned expected=seed;")
    replace("unsigned batch=0;", "unsigned batch=seed;")
    replace("if(!buf)exit(5);", """if(!buf)exit(5);
   if(probe==1 && b==1)while(!READ(abort_req))ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
   """)
    replace("fread((unsigned char*)buf+bytes,1,sizeof dma[0]-bytes,stdin)",
            "probe_read((unsigned char*)buf+bytes,sizeof dma[0]-bytes)")
    replace("if(ferror(stdin)){flags=", "if(probe==5 || ferror(stdin)){flags=")
    replace("WRITE(abort_req,1u);", """if(probe==1 && READ(halves[1].state)!=DMA_FILLING)exit(61);
       if(probe==2 && READ(halves[1].state)!=DMA_READY)exit(62);
       WRITE(abort_req,1u);""")
    replace("++expected;", """++expected;
     if(probe==3){
       (void)ulTaskNotifyTake(pdTRUE,0);
       xTaskNotifyGive(feeder);
     }""")
    replace("""while(!READ(abort_req) && READ(tel_seq)!=expected)
       ulTaskNotifyTake(pdTRUE,portMAX_DELAY);""","""while(!READ(abort_req) && READ(tel_seq)!=expected){
       ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
       if(probe==3 && READ(tel_seq)!=expected)stale++;
     }""")
    replace("WRITE(cls_seq,token);","WRITE(cls_seq,token+(probe==7));")
    replace("if(!READ(producer_stopped) || token!=READ(cap_seq))exit(5);",
            """if(!READ(producer_stopped) || token!=READ(cap_seq))exit(5);
     if(probe==3 && stale<2)exit(63);
     if(probe==4 && token!=1u)exit(64);""")
    path=tmp/"injected.c"
    path.write_text(s,encoding="utf-8")
    return path


def fault_tests(exe,path,quiet):
    bad=bytearray(d.waveform(768,(30,300)))
    d.PAIR.pack_into(bad,400,4096,512)
    for mode in range(1,8):
        path.write_bytes(bad if mode<=2 else quiet if mode in (3,4)
                         else d.waveform(768,(30,300)))
        p=sp.run([exe,path,str(mode)],cwd=d.ROOT,capture_output=True,timeout=12)
        try:
            if mode==7:
                d.require(p.returncode==5 and not p.stdout,"wrong corrupt-token outcome")
            elif mode in (3,4):
                d.check_valid(d.Case("batch",b"",(8222,)),d.decode(p.stdout),p.returncode)
            else:
                integrity.check(p,() if mode==6 else (30,),int(mode<=2))
        except ValueError as e:
            raise ValueError(f"fault mode {mode} exit={p.returncode}: {e}") from e
    print("7 private injection checks passed",flush=True)


def delayed(exe,path,writer):
    # Split a pair, or delay reading a stream larger than a typical pipe.
    starts=tuple(range(30,500000,250))
    data=d.waveform(500000,starts)
    if not writer:
        path.write_bytes(data)
    with sp.Popen([exe,"-" if writer else path],cwd=d.ROOT,
                  stdin=sp.PIPE if writer else sp.DEVNULL,
                  stdout=sp.PIPE,stderr=sp.PIPE) as p:
        try:
            if writer:
                p.stdin.write(data[:3])
                p.stdin.flush()
            time.sleep(0.15)
            out,err=p.communicate(input=data[3:] if writer else None,timeout=60)
        finally:
            if p.poll() is None:
                p.kill()
                p.communicate()
        d.check_valid(d.Case("delayed",data,starts),d.decode(out),p.returncode)


def build(tmp):
    src=FW/"main.c"
    # Match build.py. Never link a second detector by wildcard.
    modules=[FW/(x+".c") for x in
             "dsp calibration classifier statistics anomaly uart acquisition ring_buffer".split()]
    common=["gcc","-O2","-std=c11","-DRTOS","-I"+str(FW),"-Ivendor/include","-Ivendor/win"]
    kernel=["vendor/tasks.c","vendor/list.c","vendor/queue.c","vendor/win/port.c","-lwinmm"]
    totals=[]
    replay_flags=["-DHP_REPLAY_BATCH_ACK","-DconfigTASK_NOTIFICATION_ARRAY_ENTRIES=2"]
    for name,entry,extra in (("baseline",src,[]),("replay",src,replay_flags)):
        exe=tmp/(name+".exe")
        flags=common+extra
        totals.append(layout(tmp,name,entry,flags))
        warnings=["-Wall","-Wextra"] if extra else []
        sp.run([*flags,*warnings,entry,*modules,*kernel,"-o",exe],cwd=d.ROOT,check=True)
    old,new=totals
    print("Named host bytes     baseline   replay    delta")
    for k,n in new.items():
        b=old.get(k,0)
        print(f"{k:20} {b:8} {n:8} {n-b:+8}")
    b,n=sum(old.values()),sum(new.values())
    print(f"{'subtotal':20} {b:8} {n:8} {n-b:+8}")
    print("Host PE sections (separate from named subtotal, not target SRAM):",flush=True)
    sp.run(["size",tmp/"baseline.exe",tmp/"replay.exe"],check=True)
    sp.run([*common,*replay_flags,fault_source(tmp),*modules,*kernel,"-o",tmp/"injected.exe"],
           cwd=d.ROOT,check=True)
    return tmp/"replay.exe"


def run(exe,path,data,pipe=False):
    if not pipe:
        path.write_bytes(data)
    p=sp.run([exe,"-" if pipe else path],cwd=d.ROOT,capture_output=True,
             input=data if pipe else None,timeout=60 if len(data)>500000 else 12)
    if p.returncode not in (0,1):
        raise ValueError(f"replay exit {p.returncode} stderr={p.stderr[:160]!r}")
    return p


def checks(exe,path,quick):
    tag="startup"

    def check(name,data,starts,bits=None,pipe=False):
        nonlocal tag
        tag=name
        p=run(exe,path,data,pipe)
        if bits is None and starts:
            d.check_valid(d.Case(name,data,starts),d.decode(p.stdout),p.returncode)
        else:
            integrity.check(p,starts,bits)

    try:
        quiet=d.QUIET*4095+d.PAIR.pack(513,513)+d.QUIET*4096
        valid=quiet+d.waveform(512,(30,))
        check("two quiet batches",valid,(8222,))
        check("closed pipe",valid,(8222,),pipe=True)
        check("pipe tail",valid+b"abc",(8222,),0,pipe=True)
        check("exact quiet EOF",quiet,())
        check("straddling batch",d.waveform(4352,(30,4090)),(30,4090))
        for t in (100,4095,4096,8191):
            starts=tuple(range(30,t-21,250))
            bad=bytearray(d.waveform(t+768,starts+(t+100,)))
            d.PAIR.pack_into(bad,t*4,4096,512)
            check(f"abort at {t}",bad,starts,1)
        for n in (1,2,3):
            check(f"batch tail {n}",d.waveform(4096,(30,))+b"abc"[:n],(30,),0)
        tag="129 events in one batch"
        dense=tuple(range(30,30+129*30,30))
        p=run(exe,path,d.waveform(4096,dense))
        expected=[d.rbc(t) for t in dense[:128]]+[("F",(512,128,1))]
        d.require(p.returncode==1 and d.decode(p.stdout)==expected,"loss/prefix mismatch")
        for writer in (True,False):
            tag="paused writer" if writer else "paused reader"
            delayed(exe,path,writer)
        print("15 directed checks passed",flush=True)
        tag="private injection"
        fault_tests(exe.with_name("injected.exe"),path,valid)
        cases=list(d.cases())
        for case in cases:
            tag=case.name
            p=run(exe,path,case.data)
            frames=d.decode(p.stdout)
            if case.kind in ("clean","edge"):
                d.check_valid(case,frames,p.returncode)
            else:
                d.check_invalid(case,frames,p.returncode)
        print(len(cases),"boundary checks passed",flush=True)
        fixtures=list(integrity.fixtures())
        for name,data,starts,bits in fixtures:
            check(name,data,starts,bits)
        print(len(fixtures),"integrity checks passed",flush=True)
        for name,n,starts in cadence.streams():
            tag=name
            data=d.waveform(n,starts)
            p=run(exe,path,data)
            frames=d.decode(p.stdout)
            d.check_valid(d.Case(name,data,starts),frames,p.returncode)
            if frames[-3][1][1]>128:
                raise ValueError("invalid peak")
            print(name,len(starts),"events, peak",frames[-3][1][1],flush=True)
        if not quick:
            pool=[c for c in cases if c.name in ("clean/4096","tail3/4096","active/4096","edge/4096/+0")]
            if len(pool)!=4:
                raise ValueError("unexpected completion fixtures")
            jobs=pool*60
            random.Random(20270106).shuffle(jobs)
            for i,c in enumerate(jobs,1):
                check(f"repeat {i} {c.name}",c.data,c.starts,None if c.kind in ("clean","edge") else 0)
            print(len(jobs),"randomized completion checks passed")
    except (ValueError,sp.TimeoutExpired) as exc:
        raise ValueError(f"{tag}: {exc}") from exc
    print("DMA-3C integration PASS"+(" (quick)" if quick else ""))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick",action="store_true")
    args=parser.parse_args()
    try:
        with TemporaryDirectory(prefix="hp_replay_") as folder:
            checks(build(Path(folder)),Path(folder)/"stream.bin",args.quick)
    except (ValueError,OSError,sp.CalledProcessError) as exc:
        sys.exit(f"FAIL {exc}")
