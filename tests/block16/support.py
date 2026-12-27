"""Run from a HemoPulse checkout. Only temporary build files are created."""
from pathlib import Path
import random
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd()
FW = ROOT / "firmware"
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "tests")]
from dma3j import stream
from uart_decoder import decode
import dma3o as profiler
import dma3p

PAIR = struct.Struct("<HH")
Q = PAIR.pack(512, 512)
HIGH = PAIR.pack(1952, 1448)
LD = profiler.LD
ARM = "arm-none-eabi-gcc"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def fixtures():
    src = bytes(stream(8, 250, 30, False)[:8192])
    yield "quiet", Q*2048
    yield "20k", src
    yield "doublets", bytes(stream(8, 250, 30, True)[:8192])
    yield "wide100", Q*400 + HIGH*100 + Q*1548
    yield "clog38", (Q*30 + HIGH*38 + Q*1432 + Q*30 + HIGH*38 + Q*480)
    yield "busy", (HIGH*10 + Q*6)*128
    for amp in (8, 12, 16):
        rng = random.Random(44)
        yield f"noise{amp}", b"".join(struct.pack("<H", x+rng.randint(-amp, amp))
                                      for x, in struct.iter_unpack("<H", src))
    for label, z, s in (("Z", 20, 0), ("S", 0, 20), ("both", 20, 20)):
        for end in (1408, 2048):
            buf = bytearray(src)
            for i in range(768, end):
                a, b = PAIR.unpack_from(buf, i*4)
                PAIR.pack_into(buf, i*4, a+z, b+s)
            yield label+str(end), bytes(buf)


def directed():
    # Starts and ends in mixed blocks. The other lane always changes.
    for ch in (0, 1):
        for offset in (1, 7, 15):
            for length in (5000, 5001, 5002):
                data = bytearray()
                for i in range(5120):
                    v = 512 if offset <= i < offset+length else 513
                    w = 512+i%2
                    data.extend(PAIR.pack(w, v) if ch else PAIR.pack(v, w))
                yield f"stuck{ch}-{offset}-{length}", bytes(data), (1 << ch if length>5000 else 0)
        for x in (0, 4095, 4096, 65535):
            sample = PAIR.pack(512, x) if ch else PAIR.pack(x, 512)
            data = Q*71+sample+Q*184
            yield f"adc{ch}-{x}", data, (1 << ch) | (16384 if x>4095 else 0)
    yield "open", Q*240+HIGH*16, 16384
    yield "tail", Q*15+b'x', 16384
    yield "short", Q*13, 0


def sources(mode):
    common = [str(HERE/"replay.c"), str(FW/"ring_buffer.c"), str(FW/"anomaly.c")]
    if mode == "ref":
        return ["-DREFERENCE", str(FW/"acquisition.c"), *common]
    return [*(["-DDISABLE_SKIP"] if mode=="slow" else []),str(HERE/("detector_v4.c" if mode=="old" else "detector.c")), *common]


def host(folder, mode, cases):
    exe = folder/(mode+".exe")
    sp.run(["gcc", "-O2", "-std=c11", "-I"+str(FW), *sources(mode),
            *[str(FW/(f+".c")) for f in ("dsp","statistics","calibration","classifier","uart")],
            "-o", exe], cwd=folder, check=True)
    output = {}
    for name,data in cases.items():
        (folder/"input").write_bytes(data)
        proc = sp.run([exe,"input","trace"],cwd=folder,capture_output=True,timeout=20)
        rows = decode(proc.stdout)
        events = [r for r in rows if r[0]=="E"]
        end = rows[len(events)]
        require(proc.returncode == int(end[0]=="F"), (name, mode, proc.returncode,end))
        output[name] = events,end,(folder/"trace").read_bytes()
    return output


def build(folder, mode):
    (folder/"link.ld").write_text(LD)
    flags = ["-O2","-std=c11","-ffunction-sections","-fdata-sections","-DBARE",
             "-I"+str(FW), *sources(mode), *[str(FW/(f+".c")) for f in ("statistics","calibration","dsp","classifier")], "-Wl,-u,classify_half","-Wl,--gc-sections","-Wl,-u,process_half","-Tlink.ld"]
    if mode in ("block", "old", "slow"):
        flags.append("-DPACKED_ARM")
    sp.run([ARM,"-mthumb","-mcpu=cortex-m7","-mfloat-abi=soft","-nostdlib",*flags,
            "-lc","-lgcc","-o","profile.elf"],cwd=folder,check=True)


def measure(folder,data,expected):
    u,ac = profiler.u,profiler.ac
    em,names,_ = dma3p.load(folder/"profile.elf","cortex-m7")
    costs, raw = [], bytearray()
    cls,events=[],[]
    count = 0
    def hook(*args):
        nonlocal count
        count += 1
    em.hook_add(u.UC_HOOK_CODE, hook)
    def read(key):
        return int.from_bytes(em.mem_read(names[key],4),"little")
    for pos in range(0,len(data),1024):
        chunk = data[pos:pos+1024]
        require(len(chunk)>=4,"no complete pair")
        em.mem_write(names["input_half"],chunk)
        em.reg_write(ac.UC_ARM_REG_R0,len(chunk)//4)
        em.reg_write(ac.UC_ARM_REG_LR,0x3f001)
        count = 0
        em.emu_start(names["process_half"]|1,0x3f000,count=1000000)
        require(em.reg_read(ac.UC_ARM_REG_PC)==0x3f000,"incomplete execution")
        costs.append(count)
        start,end = read("out"),read("in")
        raw.extend(struct.pack("<5I",read("tick"),read("fault"),read("active"),end-start,read("lost")))
        for j in range(start,end):
            raw.extend(em.mem_read(names["ring"]+32*(j%128),32))
        count=0
        em.reg_write(ac.UC_ARM_REG_LR,0x3f001)
        em.emu_start(names["classify_half"]|1,0x3f000,count=1000000)
        require(em.reg_read(ac.UC_ARM_REG_PC)==0x3f000 and read("out")==end and not read("txlost"),"classification incomplete")
        cls.append(count)
        for j in range(read("get"),read("put")):
            t,h,s,a,w,r,k,c,q=struct.unpack("<I6ihH",em.mem_read(names["tx"]+32*(j%128),32))
            events.append(["E",t,k,c,h,s,a,w,r])
        em.mem_write(names["get"],struct.pack("<I",read("put")))
        if read("fault") & 16384:
            break
    require(raw==expected[2] and events==expected[0],"ARM/native half state or pulse mismatch")
    return costs,cls


def triangle(amp, drift=0, step=0, at=50000):
    rng=random.Random(7001)
    out=bytearray()
    for i in range(100000):
        a=max(0,10-abs(i%500-260))
        b=512+i*drift//100000+(step if i>=at else 0)
        out.extend(struct.pack("<HH",b+144*a+rng.randint(-amp,amp),
                               b+round(936*a/10)+rng.randint(-amp,amp)))
    return bytes(out)

DRIFT = [(10,40),(11,20),(11,40),(12,40)]
def additional():
    for amp, d in DRIFT:
        yield f"n{amp}d{d}", triangle(amp,d)
    yield "step9gap",triangle(0,step=9)
    yield "step9near",triangle(0,step=9,at=50145)
    yield "step9edge",triangle(0,step=9,at=50270)
    yield "step40n8",triangle(8,step=40)

def missed(events):
    starts={e[1] for e in events}
    return sum(starts.isdisjoint(range(t-9,t+10)) for t in range(250,100000,500))
