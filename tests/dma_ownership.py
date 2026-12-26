"""Exercise main.c's DMA handoff directly in a private non-RTOS build.
Run python tests/dma_ownership.py. No scheduler or hardware timing claims.
"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FW = ROOT / "firmware"
HARNESS = r"""
#include <assert.h>
#include "acquisition.h"
static void checked_capture(Sample x);
#define capture checked_capture
#define STALL_TEST
#include "main.c"
#undef capture

extern unsigned tick;
static void checked_capture(Sample x){
 unsigned i=consumed%2;
 assert(READ(halves[i].state)==DMA_READING);
 if(produced-consumed==2)assert(!dma_begin(produced));
 capture(x);
}

static void handoff(unsigned first){
 produced=consumed=first;
 assert(!dma_begin(first+1));
 assert(!dma_consume(first));
 assert(!dma_complete(first,1));
 Sample *a=dma_begin(first);
 assert(a==dma[first%2]);
 assert(!dma_begin(first) && !dma_consume(first));
 assert(!dma_complete(first+1,1) && !dma_complete(first,HALF+1));
 for(unsigned i=0;i<HALF;i++)a[i]=(Sample){512,512};
 assert(dma_complete(first,HALF));
 assert(!dma_complete(first,HALF));
 Sample *b=dma_begin(first+1);
 assert(b && b!=a);
 b[0]=(Sample){512,512};
 b[1]=(Sample){65535,65535}; /* Poison beyond the valid count. */
 assert(dma_complete(first+1,1));
 assert(!dma_begin(first+2) && !dma_consume(first+1));
 unsigned before=tick;
 assert(dma_consume(first) && tick==before+HALF);
 assert(!dma_consume(first) && !dma_begin(first));
 assert(dma_begin(first+2)==a && dma_complete(first+2,0));
 assert(!dma_consume(first+2));
 assert(dma_consume(first+1) && tick==before+HALF+1);
 assert(!dma_consume(first+2) && !fault);
 assert(consumed==first+2 && produced==consumed);
 assert(halves[0].state==DMA_FREE && halves[1].state==DMA_FREE);
}

int main(int argc,char **argv){
 if(argc==1){
   handoff(0);
   handoff(UINT_MAX-1);
   handoff(UINT_MAX);
   puts("PASS ordered handoff, busy slots, stale requests, tails and wrap");
 }else{
   assert(freopen(argv[1],"rb",stdin));
   Pulse_ISR_Task(NULL);
   assert(!done && !fault && produced==16 && consumed==16 && tick==4096);
   Pulse_ISR_Task(NULL);
   assert(!done && !fault && produced==32 && consumed==32 && tick==8192);
   Pulse_ISR_Task(NULL);
   assert(done && !fault && tick==8193 && produced==33 && consumed==33);
   assert(halves[0].state==DMA_FREE && halves[1].state==DMA_FREE);
   puts("PASS two host batch returns and one-pair final transfer");
 }
 return 0;
}
"""


def main():
    with TemporaryDirectory(prefix="hp_dma_") as tmp:
        src = Path(tmp)/"handoff.c"
        exe = src.with_suffix(".exe")
        data = Path(tmp)/"stream.bin"
        src.write_text(HARNESS, encoding="ascii")
        data.write_bytes(bytes((0xff, 1, 1, 2, 1, 2, 0xff, 1))*4096 + bytes((0, 2, 0, 2)))
        # Match build.py and link exactly one detector.
        modules = [FW / (name + ".c") for name in
                   "dsp calibration classifier statistics anomaly uart acquisition ring_buffer".split()]
        subprocess.run(["gcc", "-std=c11", "-O2", "-I", str(FW),
                        str(src), *modules, "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=15)
        subprocess.run([str(exe), str(data)], check=True, timeout=15)


if __name__ == "__main__":
    main()
