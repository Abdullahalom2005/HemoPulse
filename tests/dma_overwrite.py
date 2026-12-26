"""Virtual DMA ownership experiment. Run python tests/dma_overwrite.py.

Requires gcc, dma_boundaries.py and dma_cadence.py. Builds only in a private
temporary folder under build/. The producer and overwrite guard are test code.
The C detector, queues, classifier and UART are real, but Pulse_ISR_Task and
FreeRTOS are bypassed. No hardware timing, ISR or concurrency claims.

At an illustrative 80 MHz and 5 M pairs/s the producer advances 16 cycles
per pair. Dispatch and processing costs are injected, never measured. A
release exactly at reuse wins the tie here (zero margin). A finite input
stops DMA after its last pair. Overrun aborts the harness with code 8 and
a diagnostic, without inventing a production UART flag.
"""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from dma_boundaries import BUILD, ROOT, Case, check_valid, decode, waveform
from dma_cadence import streams

HARNESS = r"""
#define STALL_TEST
#include "main.c"
#include <stdlib.h>
extern unsigned tick;

_Static_assert(HALF == 256 && sizeof(Sample) == 4, "unexpected DMA layout");
enum { PERIOD = 16 * HALF };
typedef struct { unsigned gen, count, ready; } Descriptor;

int main(int argc, char **argv){
    if(argc != 6 || !freopen(argv[1],"rb",stdin)) return 2;
    unsigned pairs = atoi(argv[2]), inject = atoi(argv[3]);
    unsigned delay = atoi(argv[4]), cost = atoi(argv[5]);
    unsigned blocks = (pairs + HALF - 1) / HALF;
    unsigned produced=0, consumed=0, available=0, ht=0, tc=0, tail=0;
    Descriptor slot[2] = {{0}};
    while(consumed < blocks){
        unsigned end = (produced+1)*HALF;
        if(end>pairs) end=pairs;
        unsigned boundary=end*16;
        Descriptor d=slot[consumed%2];
        unsigned start=(available>d.ready ? available:d.ready);
        if(consumed==inject) start+=delay;
        unsigned release=start+(consumed==inject ? cost:2048);
        /* DMA does not wait for a busy CPU. Release before same-cycle reuse. */
        if(consumed<produced && (produced==blocks || release<=boundary)){
            if(d.gen!=consumed || tick!=consumed*HALF) return 3;
            for(unsigned i=0;i<d.count;i++) capture(dma[consumed%2][i]);
            available=release;
            consumed++;
            Classify_Task(NULL);
            Telemetry_Task(NULL);
        }else{
            unsigned count=end-produced*HALF;
            if(fread(dma[produced%2],sizeof(Sample),count,stdin)!=count) return 4;
            slot[produced%2]=(Descriptor){produced,count,boundary};
            if(count<HALF) tail=count;
            else if(produced%2) tc++;
            else ht++;
            produced++;
            /* Next write starts now, unless acquisition has stopped. */
            if(produced<blocks && produced-consumed==2){
                fprintf(stderr,"OVERRUN %u %u %s %u\n",consumed,consumed%2,
                        start>=boundary ? "READY":"READING",boundary);
                return 8;
            }
        }
    }
    if(tick!=pairs || active || fgetc(stdin)!=EOF || ferror(stdin)) return 5;
    fprintf(stderr,"OK %u %u %u %u\n",ht,tc,tail,tick);
    done=1;
    Classify_Task(NULL);
    Telemetry_Task(NULL);
    return 6;
}
"""


def run(exe, path, case, block, delay, cost, expected):
    n = len(case.data)//4
    result = subprocess.run([str(exe), str(path), str(n), str(block),
                             str(delay), str(cost)], capture_output=True, timeout=60)
    frames = decode(result.stdout)
    msg = result.stderr.decode("ascii").strip()
    if expected:
        wanted = f"OVERRUN {block} {block%2} {expected} {(block+2)*4096}"
        if result.returncode != 8 or msg != wanted or any(k != "E" for k, _ in frames):
            raise ValueError(f"expected {wanted}, got exit {result.returncode} {msg}")
        # Only fully processed earlier blocks can have emitted events.
        from dma_boundaries import rbc
        prefix = [rbc(t) for t in case.starts if t+21 < block*256]
        if frames != prefix:
            raise ValueError("wrong completed event prefix")
    else:
        check_valid(case, frames, result.returncode)
        halves, tail = divmod(n, 256)
        if msg != f"OK {(halves+1)//2} {halves//2} {tail} {n}":
            raise ValueError(f"incorrect producer counts {msg}")
    return msg


def trials():
    for name, n, starts in streams():
        yield name, n, starts, 0, 0, 2048, None
    for block in (0, 1, 16, 17):
        for delay, cost, expected in ((0,4095,None), (0,4096,None),
                                      (0,4097,"READING"), (4097,2048,"READY"),
                                      (2049,2048,"READING")):
            n = (block+2)*256+1
            yield f"block-{block}", n, tuple(range(30,n-21,250)), block, delay, cost, expected
    # No third block is started. Both halves can drain after EOF.
    yield "stop-at-TC", 512, (30, 280), 0, 5000, 2048, None


def main():
    fw = ROOT / "firmware"
    passed = total = 0
    with TemporaryDirectory(dir=BUILD, prefix="dma_virtual_") as folder:
        source = Path(folder)/"virtual.c"
        exe = Path(folder)/"virtual.exe"
        path = Path(folder)/"stream.bin"
        source.write_text(HARNESS, encoding="ascii")
        # Match build.py and link exactly one detector.
        modules = [fw / (name + ".c") for name in
                   "dsp calibration classifier statistics anomaly uart acquisition ring_buffer".split()]
        subprocess.run(["gcc", "-std=c11", "-O2", "-I", str(fw), str(source),
                        *modules, "-o", str(exe)], check=True)
        print("case             delay cost  result and producer diagnostics")
        for name, n, starts, block, delay, cost, expected in trials():
            total += 1
            case = Case(name, waveform(n, starts), starts)
            path.write_bytes(case.data)
            label = f"{name:16} {delay:4} {cost:4}"
            try:
                msg = run(exe, path, case, block, delay, cost, expected)
                print(label, "PASS", msg)
                passed += 1
            except (ValueError, subprocess.TimeoutExpired) as err:
                print(label, "FAIL", err)
    print(f"{passed}/{total} virtual DMA checks passed (includes expected overruns)")
    return int(passed != total)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError) as err:
        print(err, file=sys.stderr)
        sys.exit(2)
