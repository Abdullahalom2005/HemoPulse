"""Opt-in build and matched benchmarks. Nothing here replaces the standard binaries."""
import csv
import re
import statistics
import subprocess
import sys
from pathlib import Path

root=Path(__file__).resolve().parents[1]
build=root/'build'
build.mkdir(exist_ok=True)
if not (build/'templates.h').exists():
    subprocess.run([sys.executable,'tests/build_reconstruction.py'],cwd=root,check=True)

def run(*cmd):
    return subprocess.check_output(cmd,cwd=build,text=True)

flags='-std=c11 -O2 -Wall -Wextra -I../firmware -I.'.split()
base=['-DDSP_EXPERIMENT']
full=base+['-DAUTO_SYNC','-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
modes={'light':[], 'adaptive':base, 'fast':base+['-DDSP_FAST'],
       'full':full,'full_fast':full+['-DDSP_FAST']}
common='calibration dsp classifier statistics anomaly uart ring_buffer'.split()
def src(name):
    return '../firmware/'+name+'.c'

run('gcc',*flags,*base,'-DDSP_FAST','../tests/fast_math.c',src('calibration'),'-o','fast_math.exe')
print(run(build/'fast_math.exe'),flush=True)
for mode,defines in modes.items():
    units=common+['adaptive_dsp' if defines else 'acquisition']
    if '-DOVERLAP' in defines:units+=['channel_sync','overlap']
    for kind in ('time','replay'):
        harness='../tests/profile_latency.c' if kind=='time' else ('../tests/dsp_replay.c' if defines else src('main'))
        run('gcc',*flags,*defines,harness,*map(src,units),'-o',f'opt_{kind}_{mode}.exe')

# Collect repeated block measurements. Single calls can be shorter than a timer tick.
samples={}
for j in range(7):
    for mode in (list(modes) if j%2==0 else reversed(modes)):
        for row in csv.reader(run(build/f'opt_time_{mode}.exe').splitlines()):
            samples.setdefault((mode,row[0]),[]).append(list(map(int,row[1:])))
with (build/'fast_host.csv').open('w',newline='') as f:
    w=csv.writer(f)
    w.writerow('mode operation calls_per_run median_mean_ns median_p99_ns max_ns'.split())
    for key,values in samples.items():
        calls,mean,p99,maximum=zip(*values)
        w.writerow([*key,calls[0],statistics.median(mean),statistics.median(p99),max(maximum)])
        if key[1] in ('capture_32','decide_record'):print(key,statistics.median(mean),flush=True)

# Extract relocation targets per function, separating setup from event arithmetic.
with (build/'fast_arm.csv').open('w',newline='') as f:
    w=csv.writer(f)
    w.writerow('core mode object function instructions division_helpers'.split())
    for core in ('cortex-m4','cortex-m7'):
        for mode,defines in modes.items():
            for unit in ('adaptive_dsp' if defines else 'acquisition','calibration','dsp','classifier'):
                obj=f'opt_{core}_{mode}_{unit}.o'
                run('arm-none-eabi-gcc',*flags,*defines,'-mcpu='+core,'-mthumb','-mfloat-abi=soft',
                    '-fstack-usage','-c',src(unit),'-o',obj)
                disasm=run('arm-none-eabi-objdump','-dr',obj)
                found=set()
                for name,body in re.findall(r'(?ms)^[0-9a-f]+ <([^>]+)>:\n(.*?)(?=^[0-9a-f]+ <|\Z)',disasm):
                    found.add(name)
                    helpers=re.findall(r'R_ARM_\w+\s+(__aeabi_\w*div\w*)',body)
                    count=len(re.findall(r'(?m)^\s*[0-9a-f]+:\s+[0-9a-f]{4}\s',body))
                    w.writerow([core,mode,unit,name,count,' '.join(helpers)])
                    if '-DDSP_FAST' in defines and name in ('volume','area_q16','features','decide'):
                        assert not helpers,(core,name,helpers)
                if unit=='calibration' and defines:assert {'volume','area_q16'}<=found
