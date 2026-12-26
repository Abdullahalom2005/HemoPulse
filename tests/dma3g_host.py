"""Host component benchmark for member1 and pinned DMA-3D adaptive code.
Run from repo root beside dma3d_arm.py and dma3d_waveforms.py.
No scheduler, peripheral model, TX, model equivalence or target timing claim.
Inputs are deterministic diagnostics, not scoring data. Timing excursions
are reported separately from errors in workload integrity.
"""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import tempfile,subprocess as sp,struct,platform,os,csv,math,argparse
import dma3d_arm as arm

C=r"""
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "acquisition.h"
#ifdef OVERLAP
#include "overlap.h"
#include "channel_sync.h"
#endif
typedef unsigned long long U;
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static U freq;
static U now(void){LARGE_INTEGER x;if(!QueryPerformanceCounter(&x))exit(40);return x.QuadPart;}
static U cpu_ns(void){
 FILETIME a,b,k,u;
 if(!GetProcessTimes(GetCurrentProcess(),&a,&b,&k,&u))exit(41);
 return 100*(((U)k.dwHighDateTime<<32)+k.dwLowDateTime+((U)u.dwHighDateTime<<32)+u.dwLowDateTime);
}
#else
#include <time.h>
static U freq=1000000000;
static U clock_ns(clockid_t id){struct timespec t;if(clock_gettime(id,&t))exit(40);return (U)t.tv_sec*1000000000+t.tv_nsec;}
static U now(void){return clock_ns(CLOCK_MONOTONIC);}
static U cpu_ns(void){return clock_ns(CLOCK_PROCESS_CPUTIME_ID);}
#endif
static Sample samples[5000000];
static Event output[20000],first[20000];
static U halves[20000], splitting[10000], layer[10000], decision[20000];
static unsigned hn,sn,en;
static void run(unsigned n,int timed){
 for(unsigned pos=0;pos<n;pos+=256){
   unsigned end=pos+256<n?pos+256:n;
   U start=timed?now():0;
   for(unsigned j=pos;j<end;j+=32){
     unsigned m=end-j<32?end-j:32;
     for(unsigned k=0;k<m;k++)capture(samples[j+k]);
#ifdef OVERLAP
     service_sync(samples+j,m);
#endif
   }
   if(timed && end-pos==256)halves[hn++]=now()-start;
   while(out!=READ(in)){
     if(sn>=10000 || en>=20000)exit(6);
     U a=timed?now():0;
     Pulse src=ring[out%HP_CAPACITY],parts[3];int count=0;
#ifdef OVERLAP
     if(src.s && !src.qc)count=overlap_split(&src,parts);
#endif
     if(!count)parts[count++]=src;
     WRITE(out,out+1);
     U b=timed?now():0;
     for(int k=0;k<count;k++){
       if(en>=20000)exit(6);
       U d=timed?now():0;
       Event e=decide(parts[k]);
       if(timed)decision[en]=now()-d;
       record_event(e);
       output[en++]=e;
     }
     if(timed){layer[sn]=now()-a;splitting[sn]=b-a;}
     sn++;
   }
 }
}
int main(int argc,char **argv){
 if(argc!=6)return 2;
 unsigned n=atoi(argv[1]),step=atoi(argv[2]),pair=atoi(argv[3]),loops=atoi(argv[4]);
 if(!loops || !step || n>5000000 || n/step>10000)return 3;
#ifdef _WIN32
 LARGE_INTEGER f;if(!QueryPerformanceFrequency(&f))return 40;freq=f.QuadPart;
#endif
 for(unsigned i=0;i<n;i++){
   int j=(int)(i%step)-30,z=0,s=0;
   if(j>=0 && j<(pair?30:20)){
     if(pair){
       int a=8-abs(j-7),b=8-abs(j-21);
       if(a<0)a=0;
       if(b<0)b=0;
       z=80*a+80*b;s=50*a+90*b;
     }else{z=1440;s=936;}
   }
   samples[i]=(Sample){512+z,512+s};
 }
 U timer=~(U)0;
 for(int j=0;j<1000;j++){U a=now();U b=now();if(b-a<timer)timer=b-a;}
 U c=cpu_ns(),t=now();
 for(unsigned l=0;l<loops;l++){
   sn=en=hn=0;
   run(n,loops==1);
   if(sn!=n/step || lost || active || out!=in || fault)return 7;
#ifdef OVERLAP
   if(overlap_skipped() || (stats.flags&NO_WAVE))return 8;
   if(en!=sn*(1+pair))return 9;
#else
   if(en!=sn)return 9;
#endif
   if(stats.total!=en*(l+1))return 10;
   if(!l)for(unsigned j=0;j<en;j++)first[j]=output[j];
 }
 U elapsed=now()-t,used=cpu_ns()-c;
 FILE *fp=fopen(argv[5],"wb");if(!fp)return 11;
 U header[]={freq,timer,elapsed,used,hn,sn,en,peak,lost,stats.flags};
 fwrite(header,sizeof header,1,fp);
 fwrite(first,sizeof(Event),en,fp);
 if(loops==1){
   fwrite(halves,sizeof(U),hn,fp);fwrite(splitting,sizeof(U),sn,fp);
   fwrite(layer,sizeof(U),sn,fp);fwrite(decision,sizeof(U),en,fp);
 }
 return fclose(fp)!=0;
}
"""

def build(folder,adaptive):
    folder.mkdir()
    if adaptive:
        arm.stage(folder)
        names="adaptive_dsp calibration classifier statistics anomaly ring_buffer channel_sync dsp adapter slot0 slot1 slot2 uart".split()
        flags=["-DDSP_EXPERIMENT","-DAUTO_SYNC","-DSHARED_GUARD","-DOVERLAP"]
    else:
        names="acquisition calibration classifier statistics anomaly ring_buffer dsp uart".split()
        for f in [s+".c" for s in names]+["dsp.h","acquisition.h","fixed_point.h"]:
            (folder/f).write_bytes((Path("firmware")/f).read_bytes())
        flags=[]
    (folder/"bench.c").write_text(C,encoding="ascii")
    sp.run(["gcc","-O2","-std=c11","-I.",*flags,"bench.c",*[x+".c" for x in names],
            "-o","bench.exe"],cwd=folder,check=True)

def trial(folder,n,step,pair,loops):
    p=sp.run([str(folder/"bench.exe"),str(n),str(step),str(pair),str(loops),"raw.bin"],
             cwd=folder,timeout=120)
    if p.returncode:raise ValueError(f"{folder.name} workload {(n,step,pair,loops)} exit={p.returncode}")
    data=(folder/"raw.bin").read_bytes()
    freq,timer,elapsed,cpu,h,s,e,peak,lost,flags=struct.unpack_from("<10Q",data)
    if lost or s!=n//step or h!=(n//256 if loops==1 else 0):raise ValueError("invalid counters")
    pos=80+32*e
    events=data[80:pos]
    if len(events)!=32*e:raise ValueError("truncated output")
    if not pair:
        for i,row in enumerate(struct.iter_unpack("<I5iiI",events)):
            if abs(row[0]-(step*i+30))>3 or row[6]!=1:
                raise ValueError(f"Expected RBC near {step*i+30}, got {row}")
    times={}
    if loops==1:
        for tag,count in (("half",h),("take",s),("layer2",s),("decide",e)):
            times[tag]=[v*1e6/freq for v in struct.unpack_from(f"<{count}Q",data,pos)]
            pos+=8*count
    if pos!=len(data):raise ValueError("unexpected result size")
    return events,times,(freq,timer,elapsed,cpu,peak,flags)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--trials",type=int,default=3)
    args=ap.parse_args()
    if not 1<=args.trials<=20:ap.error("trials must be 1..20")
    print(platform.platform(),platform.processor(),sp.check_output(["gcc","--version"],text=True).splitlines()[0])
    print("DSP",arm.w.REV,"-O2 -std=c11. 5 MSPS input. Host components only.")
    print("CPU = process CPU / represented input duration, one core. Wall = elapsed / same duration.")
    print("Timer included. Threshold excursions are observations. No scheduler or UART timing.")
    Path("build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hp_host_") as root, tempfile.NamedTemporaryFile(
            mode="w",prefix="host_profile_",suffix=".csv",dir="build",delete=False,newline="") as log:
        print("Raw results",log.name)
        csvout=csv.writer(log)
        csvout.writerow(["variant","case","trial","metric","index","value","unit"])
        for variant in ("reference","adaptive"):
            folder=Path(root)/variant
            build(folder,variant=="adaptive")
            for case,n,spacing,pair in [("10k-1s",5000000,500,0),("20k-100ms",500000,250,0),
                                          ("doublets-100ms",500000,250,1)]:
                loops=10 if n==5000000 else 100
                events,_,(freq,timer,wall,cpu,peak,flags)=trial(folder,n,spacing,pair,loops)
                represented=loops*n/5e6
                pct=100*cpu/1e9/represented
                ratio=100*wall/freq/represented
                print(f"\n{variant} {case} E={len(events)//32} peak={peak} flags={flags} CPU={pct:.2f}% wall={ratio:.2f}% timerMin={timer*1e6/freq:.3f}us",flush=True)
                for metric,v in [("cpu",pct),("wall",ratio)]:
                    csvout.writerow([variant,case,0,metric,0,v,"%"])
                combined={}
                for i in range(args.trials):
                    ev,metrics,_=trial(folder,n,spacing,pair,1)
                    if events!=ev:raise ValueError(f"Repeated and timed event payloads differ: {variant} {case}")
                    for tag,values in metrics.items():
                        combined.setdefault(tag,[]).extend(values)
                        csvout.writerows((variant,case,i+1,tag,k,v,"us") for k,v in enumerate(values))
                print("metric        n    p50_us   p99_us    max_us    over")
                for tag,values in combined.items():
                    values.sort();count=len(values)
                    threshold={"half":51.2,"layer2":15,"decide":15}.get(tag)
                    over=sum(v>threshold for v in values) if threshold else "-"
                    print(f"{tag:8} {count:6} {values[(count-1)//2]:9.3f} {values[math.ceil(.99*count)-1]:8.3f} {values[-1]:9.3f} {over:>7}")
                log.flush()
    print("Integrity checks passed. Doublets are input windows. Timing limits are reported separately.")

if __name__=="__main__":
    try:main()
    except (ValueError,OSError,sp.SubprocessError) as exc:sys.exit(f"FAIL: {exc}")
