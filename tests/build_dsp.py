"""Compile two isolated host replays without changing the team's build."""
from pathlib import Path
import subprocess
import os

root = Path(__file__).resolve().parents[1]
os.chdir(root)
Path('build').mkdir(exist_ok=True)
common = ['gcc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Ifirmware']
sources = ['firmware/'+f+'.c' for f in
           'main dsp calibration classifier anomaly statistics uart ring_buffer'.split()]
for name,source in [('baseline','acquisition'),('adaptive','adaptive_dsp'),('trace','adaptive_dsp')]:
    flags = ['-DDSP_TRACE'] if name=='trace' else []
    units=sources if name=='baseline' else ['-DDSP_EXPERIMENT','tests/dsp_replay.c',*sources[1:]]
    subprocess.run(common+flags+units+['firmware/'+source+'.c','-o','build/'+name+'.exe'],check=True)
