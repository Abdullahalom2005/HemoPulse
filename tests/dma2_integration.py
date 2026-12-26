"""Run python -B tests/dma2_integration.py. Builds default and opt-in hosts
in a temporary directory. Tests DMA ownership, EOF, faults and virtual timing.
Does not test FreeRTOS or apply the separate CPU budget model.
"""
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import dma_boundaries as d
import dma_cadence as cadence
import input_integrity as integrity


def require(ok, why):
    if not ok:
        raise ValueError(why)


def normalized(p):
    rows = d.decode(p.stdout)
    for tag, fields in rows:
        if tag in ("S", "F"):
            require(0 <= fields[1] <= 128, "invalid queue depth")
    return p.returncode, [(k, v[:1]+v[2:] if k in ("S","F") else v) for k,v in rows]


def experiment(tmp):
    fw = d.ROOT/"firmware"
    exe, ref, path = [tmp/n for n in ("virtual.exe","ref.exe","pairs.bin")]
    # Match build.py and link exactly one detector.
    modules = [fw / (name + ".c") for name in
               "main dsp calibration classifier statistics anomaly uart acquisition ring_buffer".split()]
    for flags, target in ((["-DHP_DMA_VIRTUAL"],exe),([],ref)):
        sp.run(["gcc","-O2","-std=c11","-I",fw,*flags,*modules,"-o",target],check=True)

    def run(binary,*args):
        return sp.run([binary,path,*map(str,args)],stdin=sp.DEVNULL,
                      capture_output=True,timeout=60)

    def compare(name, data, block=0, delay=0, cost=2048):
        path.write_bytes(data)
        a,b=run(ref),run(exe,block,delay,cost)
        msg=b.stderr.decode("ascii",errors="replace").strip()
        require(a.returncode in (0,1) and msg.startswith("END ") and
                normalized(a)==normalized(b),f"{name}: replay mismatch rc={b.returncode} {msg}")
        return b

    n=0
    for c in d.cases():
        compare(c.name,c.data)
        n+=1
    print(f"{n} boundary replays matched DMA-1")
    n=0
    for name,data,starts,bits in integrity.fixtures():
        p=compare(name,data)
        integrity.check(p,starts,bits)
        n+=1
    print(f"{n} integrity replays matched DMA-1 and exact fault expectations")
    for name,pairs,starts in cadence.streams():
        data=d.waveform(pairs,starts)
        p=compare(name,data)
        frames=d.decode(p.stdout)
        d.check_valid(d.Case(name,data,starts),frames,p.returncode)
        print(f"{name} matched, peak={frames[-3][1][1]}")
    for block in (0,1,16,17):
        data=d.waveform((block+2)*256+1,(30,))
        for work in (4095,4096):
            compare("safe",data,block,0,work)
        for delay,work,state in ((0,4097,"READING"),(4097,2048,"READY"),
                                 (2049,2048,"READING")):
            path.write_bytes(data)
            p=run(exe,block,delay,work)
            expected=f"OVERRUN {block} {state} {(block+2)*4096}"
            require(p.returncode==8 and p.stderr.decode().strip()==expected and
                    d.decode(p.stdout)==([d.rbc(30)] if block else []),
                    f"{expected}, got {p.returncode} {p.stderr!r}")
    print("8 deadline checks and 12 expected reuse refusals passed")
    compare("rounded final cycle",d.waveform(513,(30,)),0,4095,1)
    # Both slots full at EOF: no more writes, so the consumer can finish late.
    compare("late EOF",d.waveform(512,(30,280)),0,5000)
    # First half still active at its boundary, second half releases it.
    compare("ordered release",d.waveform(512,(246,)),0,5000)
    compare("ordered active",d.waveform(512,(30,))[:-40]+d.HIGH*10,0,5000)
    # Tail bytes following two full halves must not trigger a third write.
    tail=compare("ordered tail",d.waveform(512,(246,))+d.QUIET[:3],0,5000)
    integrity.check(tail,(246,),0)
    # A partial final half becomes ready while its predecessor is being read.
    partial=compare("short final",d.waveform(280,(246,)),0,0,4095)
    d.check_valid(d.Case("short final",b"",(246,)),d.decode(partial.stdout),partial.returncode)
    for pairs,delay in ((768,0),(512,5000)):
        data=bytearray(d.waveform(pairs,(30,300)))
        d.PAIR.pack_into(data,100*4,4096,512)
        p=compare("abort",data,0,delay)
        integrity.check(p,(30,),1)
        require(p.stderr.strip()==b"END 100 1","abort did not stop at pair 100 or cancel one slot")
    print("Ordered EOF and malformed ADC cancellation passed (FILLING and READY)")
    for bad in ("-1","x","4294967296","0"):
        require(run(exe,0,0,bad).returncode==2,"invalid cost accepted")
    print("DMA-2 integration PASS")


if __name__=="__main__":
    try:
        with TemporaryDirectory(prefix="dma2_") as folder:
            experiment(Path(folder))
    except (ValueError,OSError,sp.SubprocessError) as e:
        sys.exit(f"FAIL {e}")
