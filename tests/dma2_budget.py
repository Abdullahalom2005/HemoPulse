"""Report-only DMA-2 single-core budget experiment. Run python -B tests/dma2_budget.py.
Use validated host E timestamps for 20-pair rectangular pulses only. The
two-sample filter releases at onset+21. Simulate capture > classify > TX,
preemption with remaining service retained, no context switch charges.
Costs are illustrative cycles, not measurements. Capture cost scales with
valid pairs. Classify holds its input until service completes (conservative
for record_event). TX cost is CPU service only. Wire rate is separate.
Equal-time lower-task completion precedes the next DMA dispatch. After EOF
drain both queues. A finite burst can hide overload in a backlog.
"""
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import dma_boundaries as d
from dma_cadence import streams, HALF, CAPACITY

# Example at 80 MHz and 5 million pairs/s.
CYCLES_US = 80
PAIR = 16
LIMIT = 15*CYCLES_US
# cycles per full half, per classification and per TX event
PROFILES = [(2048,600,512), (2048,1200,512), (2048,1200,752),
            (2048,1200,800), (2048,1200,1024), (3072,1200,512),
            (4096,1200,512)]


def require(ok, text):
    if not ok:
        raise ValueError(text)


def simulate(pairs, starts, cap, cls, tx, capacity=CAPACITY):
    require(0 < cap <= HALF*PAIR and cls>0 and tx>0, "invalid costs")
    cq, tq = deque(), deque()
    now = left_c = left_t = 0
    peak_c = peak_t = lost_c = lost_t = sent = 0
    index = worst = late = 0
    last_sent = -1
    busy = 0

    def service(stop=None):
        nonlocal now,left_c,left_t,lost_t,sent,peak_t,worst,late,last_sent,busy
        while (cq or tq) and (stop is None or now < stop):
            classify = bool(cq)
            remaining = (left_c or cls) if classify else (left_t or tx)
            use = remaining if stop is None else min(stop-now,remaining)
            now += use
            busy += use
            if classify:
                left_c = remaining-use
                if not left_c:
                    ident,published = cq.popleft()
                    worst = max(worst,now-published)
                    late += int(now-published > LIMIT)
                    if len(tq)==capacity:
                        lost_t += 1
                    else:
                        tq.append(ident)
                        peak_t = max(peak_t,len(tq))
            else:
                left_t = remaining-use
                if not left_t:
                    ident = tq.popleft()
                    require(ident > last_sent, "out-of-order output")
                    last_sent = ident
                    sent += 1
        if stop is not None:
            now = max(now,stop)

    for base in range(0,pairs,HALF):
        end = min(base+HALF,pairs)
        service(end*PAIR)
        # A partial final half can be ready before the prior half finishes.
        # No DMA reuse occurs once the source stops.
        while index < len(starts) and starts[index]+21 < end:
            offset = starts[index]+22-base
            require(1 <= offset <= end-base, "invalid release index")
            published = now+(cap*offset+HALF-1)//HALF
            if len(cq)==capacity:
                lost_c += 1
            else:
                cq.append((index,published))
                peak_c = max(peak_c,len(cq))
            index += 1
        cost = (cap*(end-base)+HALF-1)//HALF
        busy += cost
        now += cost
    service()
    require(index==len(starts)==sent+lost_c+lost_t, "event conservation failed")
    require(not left_c and not left_t and busy<=now, "invalid service accounting")
    capture_total = (cap*pairs+HALF-1)//HALF
    require(busy==capture_total+(index-lost_c)*cls+sent*tx,"cycle accounting failed")
    offered = capture_total+index*(cls+tx)
    return (100*offered/(pairs*PAIR),peak_c,peak_t,lost_c,lost_t,sent,
            worst/CYCLES_US,late,(now-pairs*PAIR)/CYCLES_US)


def self_test():
    # Published at end of half, no queue wait. Exactly 15 us is allowed.
    a=simulate(256,[234],2048,1200,512)
    require(a[1:]==(1,1,0,0,1,15,0,47),"one-event timing")
    # 1000 cycles of classification, then 3096 capture cycles preempt it.
    b=simulate(512,[234],3096,1200,512)
    require(b[6]==(1200+3096)/80 and b[7]==1,"classifier preemption")
    # No lower task service between halves at 100% capture occupancy.
    c=simulate(768,[234,490,746],4096,1200,512,1)
    require(c[1:6]==(1,1,2,0,1),"capture overflow")
    # TX remains in service when a higher priority event arrives.
    e=simulate(512,[234,490],2048,1200,1024,1)
    require(e[1:6]==(1,1,0,1,1),"TX overflow")


def main():
    self_test()
    print("Synthetic 80 MHz scenario. cap/cls/tx in cycles. Peaks and drops are events.")
    print("response = publication through classification including waits. Drain in us.")
    with TemporaryDirectory(dir=d.BUILD,prefix="dma_budget_") as tmp:
        path=Path(tmp)/"input.bin"
        for name,pairs,starts in streams():
            data=d.waveform(pairs,starts)
            path.write_bytes(data)
            p=subprocess.run([d.BUILD/"host.exe",path],cwd=d.ROOT,stdin=subprocess.DEVNULL,
                             capture_output=True,timeout=60)
            rows=d.decode(p.stdout)
            d.check_valid(d.Case(name,data,starts),rows,p.returncode)
            actual=[v[0] for k,v in rows if k=="E"]
            payload=sum(len(s) for s in p.stdout.splitlines(keepends=True)[:len(actual)])
            print(f"\n{name}: {len(actual)} verified events, E frames only "
                  f"{10*payload*5/pairs:.3f} Mbit/s at 8N1 averaged over input")
            print(" cap  cls   tx demand%  peakC peakT dropC dropT  sent maxResp_us >15us   drain_us")
            for costs in PROFILES:
                load,pc,pt,lc,lt,n,r,late,drain=simulate(pairs,actual,*costs)
                print("%4d %4d %4d %7.2f %6d %5d %5d %5d %5d %10.2f %5d %10.2f" %
                      (*costs,load,pc,pt,lc,lt,n,r,late,drain))
    print("Model checks passed. Overloaded scenarios are intentional. No target timing claim.")


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,subprocess.SubprocessError) as exc:
        sys.exit(f"FAIL {exc}")
