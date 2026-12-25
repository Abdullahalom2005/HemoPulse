import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
build = root/'build'
subprocess.run([sys.executable, 'tests/build_reconstruction.py'], cwd=root, check=True)
modules = 'adaptive_dsp overlap channel_sync reconstruction dsp calibration classifier statistics anomaly uart'.split()
flags = '-O2 -std=c11 -Wall -Wextra -fstack-usage -I../firmware -I. -DRECONSTRUCT -DDSP_EXPERIMENT -DOVERLAP -DAUTO_SYNC -DSHARED_GUARD'.split()
objects = []
for name in modules + ['million_dsp']:
    folder = 'tests' if name == 'million_dsp' else 'firmware'
    obj = 'profile_'+name+'.o'
    subprocess.run(['gcc', *flags, '-c', f'../{folder}/{name}.c', '-o', obj], cwd=build, check=True)
    objects.append(obj)
subprocess.run(['gcc', *objects, '-o', 'million_dsp.exe'], cwd=build, check=True)

# Object sizes exclude Windows startup, the synthetic source and C runtime.
import csv
with (build/'dsp_memory.csv').open('w', newline='') as f:
    writer = csv.writer(f)
    writer.writerow('module text data bss common largest_frame_bytes'.split())
    for module, obj in zip(modules, objects):
        def output(tool):
            return subprocess.check_output([tool, obj], cwd=build, text=True).splitlines()
        text, data, bss = map(int, output('size')[-1].split()[:3])
        common = sum(int(line.split()[0], 16) for line in output('nm') if ' C ' in line)
        frames = (build/obj).with_suffix('.su').read_text().splitlines()
        largest = max(int(line.split('\t')[1]) for line in frames)
        writer.writerow([module, text, data, bss, common, largest])

flags.remove('-fstack-usage')
subprocess.run(['gcc', *flags, '../tests/profile_reconstruction.c', *objects[:-1],
                '-o', 'profile_reconstruction.exe'], cwd=build, check=True)
with (build/'dsp_cpu.csv').open('wb') as report:
    subprocess.run([build/'profile_reconstruction.exe'], stdout=report, check=True)
