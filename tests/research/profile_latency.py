"""Windows only. Run tests/research/build_million.py first to generate templates.h."""
import csv
from pathlib import Path
import statistics
import subprocess

root=Path(__file__).resolve().parents[2]
build=root/'build'
flags=['gcc','-std=c11','-O2','-Wall','-Wextra','-I../firmware','-I.']
common='anomaly dsp calibration classifier statistics uart'.split()
configs={
    'reference':([],['acquisition','ring_buffer']),
    'adaptive':(['DSP_EXPERIMENT'],['adaptive_dsp','ring_buffer']),
    'overlap':(['DSP_EXPERIMENT','AUTO_SYNC','SHARED_GUARD','OVERLAP'],
               ['adaptive_dsp','ring_buffer','channel_sync','overlap']),
    'reconstruction':(['DSP_EXPERIMENT','AUTO_SYNC','SHARED_GUARD','OVERLAP','RECONSTRUCT'],
                      ['adaptive_dsp','channel_sync','overlap','reconstruction'])
}

def compile_test(name,tag,harness,previous=False):
    defines,modules=configs[name]
    exe=build/(tag+'.exe')
    units=['phase1_search.c' if previous and m=='reconstruction' else '../firmware/'+m+'.c'
           for m in common+modules]
    subprocess.run(flags+['-D'+d for d in defines]+['../tests/'+harness+'.c',*units,'-o',exe],
                   cwd=build,check=True)
    return exe

def run(exe):
    return list(csv.reader(subprocess.check_output([exe],text=True).splitlines()))

with (build/'latency.csv').open('w',newline='') as f:
    writer=csv.writer(f)
    writer.writerow('build operation calls mean_ns p99_ns max_observed_ns'.split())
    for mode in configs:
        exe=compile_test(mode,'time_'+mode,'profile_latency')
        writer.writerows([[mode,*r] for r in run(exe)])

# Rebuild only the previous search in the same harness for paired measurements.
(build/'phase1_search.c').write_bytes(subprocess.check_output(
    ['git','show','dc5f2be:firmware/reconstruction.c'],cwd=root))
exes=[compile_test('reconstruction','bench_'+str(k),'profile_reconstruction',k==0)
      for k in range(2)]
samples=[[],[]]
for k in [0,1,1,0,0,1]:
    samples[k].append(run(exes[k])[1:])
with (build/'phase2_cpu.csv').open('w',newline='') as f:
    writer=csv.writer(f)
    writer.writerow('width gap method phase1_ns phase2_ns speedup'.split())
    for i,case in enumerate(samples[0][0]):
        assert all(r[i][:4]==case[:4] for group in samples for r in group)
        old,new=[statistics.median(int(r[i][4]) for r in group) for group in samples]
        writer.writerow([*case[:3],old,new,round(old/new,2)])

# Score-loop upper bounds before early exits. Count all allowed alignments
# for each input length independently of the signal or host timing.
with (build/'search_bounds.csv').open('w',newline='') as f:
    writer=csv.writer(f)
    writer.writerow('length single_candidates pair_candidates max_residual_iterations'.split())
    for n in range(10,57):
        counts=[0,0]
        for width in range(16,33,2):
            for off in range(-7,1):
                for gap in [0,*range(4,width)]:
                    if n-9<=off+width+gap<=n+4:
                        counts[gap!=0]+=3
        writer.writerow([n,*counts,n*sum(counts)])
compile_test('reconstruction','phase1','reconstruct_host',previous=True)
