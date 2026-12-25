"""Host-only capture timing. Run python tests/capture_profile.py from repo root.

One process per synthetic workload. Time the valid-pair loop (including the
second ADC check) and queue publication. Exclude generation, draining,
classification, UART, disk I/O, interrupts and scheduling. Wall time includes
timer overhead and OS interruptions. Max is an observation, not a WCET bound.
No timing pass threshold. A nonzero exit indicates a build or integrity error.
"""
import csv
import platform
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
FLAGS = ["-O2", "-std=c11"]
CASES = [("idle-dither", 0, 0), ("10k", 500, 20), ("20k", 250, 20),
         ("20k-wide", 250, 48)]
WARM = 125
HALVES = 12500
C = r"""
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#include <time.h>
#else
#define __USE_MINGW_ANSI_STDIO 1
#include <windows.h>
#endif
#include "acquisition.h"
extern unsigned tick;
#ifdef _WIN32
static long long stamp(void){
    LARGE_INTEGER t;
    if(!QueryPerformanceCounter(&t)) exit(3);
    return t.QuadPart;
}
static long long frequency(void){
    LARGE_INTEGER f;
    if(!QueryPerformanceFrequency(&f)) exit(3);
    return f.QuadPart;
}
#else
static long long stamp(void){
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) exit(3);
    return 1000000000LL*t.tv_sec+t.tv_nsec;
}
static long long frequency(void){return 1000000000LL;}
#endif
enum { HALF=256 };
static Sample buf[2][HALF];
static long long elapsed[HALVES];
static unsigned events[HALVES];
int main(int argc,char **argv){
    if(argc!=3) return 2;
    unsigned spacing=atoi(argv[1]), width=atoi(argv[2]), next=30;
    long long hz=frequency(), overhead=hz;
    for(int i=0;i<1000;i++){
        long long t=stamp();
        long long dt=stamp()-t;
        if(dt<overhead) overhead=dt;
    }
    for(unsigned b=0;b<WARM+HALVES;b++){
        Sample *x=buf[b%2];
        for(unsigned j=0;j<HALF;j++){
            unsigned i=b*HALF+j;
            if(!spacing) x[j]=(Sample){511+2*(i%2),513-2*(i%2)};
            else if(i>=30 && (i-30)%spacing<width) x[j]=(Sample){1952,1448};
            else x[j]=(Sample){512,512};
        }
        long long t=stamp();
        for(unsigned j=0;j<HALF;j++){
            capture(x[j]);
            if(x[j].z>4095 || x[j].s>4095) return 4;
        }
        long long dt=stamp()-t;
        if(dt<0 || tick!=(b+1)*HALF || fault || lost) return 5;
        unsigned count=0;
        while(out!=READ(in)){
            Pulse p=ring[out%HP_CAPACITY];
            if(!spacing || p.start!=next || p.n!=(int)width+1 ||
               next+width+1>=tick) return 6;
            next+=spacing;
            WRITE(out,out+1);
            count++;
        }
        if(spacing && next+width+1<tick) return 7;
        if(b>=WARM){
            elapsed[b-WARM]=dt;
            events[b-WARM]=count;
        }
    }
    if(active) return 8;
    printf("%lld %lld\n",hz,overhead);
    for(unsigned i=0;i<HALVES;i++) printf("%lld %u\n",elapsed[i],events[i]);
    return 0;
}
"""


def main():
    BUILD.mkdir(exist_ok=True)
    fw = ROOT / "firmware"
    print(platform.platform(), subprocess.check_output(
        ["gcc", "--version"], text=True).splitlines()[0], *FLAGS)
    print("Host wall time in us per 256 pairs, including timer overhead")
    rows = []
    with TemporaryDirectory(dir=BUILD, prefix="profile_") as folder:
        src = Path(folder) / "capture_bench.c"
        exe = src.with_suffix(".exe")
        src.write_text(C, encoding="ascii")
        subprocess.run(["gcc", *FLAGS, f"-DWARM={WARM}", f"-DHALVES={HALVES}",
                        "-I", str(fw), str(src), str(fw/"acquisition.c"),
                        str(fw/"ring_buffer.c"), str(fw/"anomaly.c"),
                        "-o", str(exe)], check=True)
        for name, spacing, width in CASES:
            p = subprocess.run([str(exe), str(spacing), str(width)],
                               capture_output=True, text=True, timeout=60)
            if p.returncode:
                raise ValueError(f"{name} harness exit {p.returncode} {p.stderr}")
            header, *lines = p.stdout.splitlines()
            hz, overhead = map(int, header.split())
            data = [tuple(map(int, line.split())) for line in lines]
            count = sum(n for _, n in data)
            expected = HALVES*256//spacing if spacing else 0
            if len(data) != HALVES or count != expected or hz <= 0:
                raise ValueError(f"{name} incomplete or invalid replay")
            if not rows:
                print(f"{hz} ticks/s, {WARM} warm-up and {HALVES} measured halves per case")
                print("case        events    mean     p50     p99      max  >51.2us  min_timer_us")
            for i, (dt, n) in enumerate(data):
                rows.append((name, i+WARM, n, dt, hz, overhead))
            us = sorted(dt*1e6/hz for dt, _ in data)
            late = sum(dt*5_000_000 > hz*256 for dt, _ in data)
            print(f"{name:11} {count:6} {sum(us)/HALVES:7.3f} {us[HALVES//2-1]:7.3f}"
                  f" {us[(99*HALVES+99)//100-1]:7.3f} {us[-1]:8.3f} {late:8}"
                  f" {overhead*1e6/hz:12.3f}")
    with NamedTemporaryFile("w", newline="", dir=BUILD, prefix="capture_",
                            suffix=".csv", delete=False) as f:
        writer = csv.writer(f)
        writer.writerow(["case", "block", "published", "ticks", "ticks_per_s", "min_timer_ticks"])
        writer.writerows(rows)
    print("Integrity checks passed. Raw timings saved in", f.name)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
