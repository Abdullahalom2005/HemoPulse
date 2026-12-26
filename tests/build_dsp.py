"""Compile isolated host replays without changing the team's build."""
from pathlib import Path
import subprocess
import os

root = Path(__file__).resolve().parents[1]
os.chdir(root)
Path('build').mkdir(exist_ok=True)
common = ['gcc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Ifirmware']
sources = ['firmware/'+f+'.c' for f in
           'main dsp calibration classifier anomaly statistics uart ring_buffer'.split()]
for name,source in [('baseline','acquisition'),('adaptive','adaptive_dsp'),('trace','adaptive_dsp'),
                    ('auto','adaptive_dsp'),('sync_log','adaptive_dsp'),('guard','adaptive_dsp'),
                    ('overlap','adaptive_dsp')]:
    flags = ['-DDSP_TRACE'] if name=='trace' else []
    if name in ('auto','sync_log','guard','overlap'):
        flags+=['-DAUTO_SYNC','firmware/channel_sync.c']
    if name in ('guard','overlap'):
        flags+=['-DSHARED_GUARD']
    if name=='overlap':
        flags+=['-DOVERLAP','firmware/overlap.c']
    if name=='sync_log':
        flags+=['-DSYNC_LOG']
    units=sources if name=='baseline' else ['-DDSP_EXPERIMENT','tests/dsp_replay.c',*sources[1:]]
    subprocess.run(common+flags+units+['firmware/'+source+'.c','-o','build/'+name+'.exe'],check=True)

subprocess.run(common+['-DWAVE_SLOTS=1','tests/overlap_owner.c','firmware/overlap.c','-o','build/overlap_owner.exe'],check=True)
subprocess.run(['build/overlap_owner.exe'],check=True)
subprocess.run(common+['tests/overlap_owner.c','firmware/overlap.c','-o','build/owner3.exe'],check=True)
subprocess.run(['build/owner3.exe'],check=True)

contract = ['firmware/'+name+'.c' for name in 'dsp calibration classifier anomaly statistics uart'.split()]
subprocess.run(common+['-DWAVE_SLOTS=1','-DDSP_EXPERIMENT','-DOVERLAP','tests/classifier_contract.c',*contract,
                       'firmware/adaptive_dsp.c','firmware/overlap.c','firmware/ring_buffer.c',
                       '-o','build/classifier_contract.exe'],check=True)
subprocess.run(['build/classifier_contract.exe'],check=True)
subprocess.run(['build/classifier_contract.exe','delayed'],check=True)

subprocess.run(common+['-DDSP_EXPERIMENT','-DOVERLAP','tests/classifier_contract.c',*contract,
                       'firmware/adaptive_dsp.c','firmware/overlap.c','firmware/ring_buffer.c',
                       '-o','build/waves.exe'],check=True)
for delay in (256,512,4096):
    subprocess.run(['build/waves.exe',str(delay)],check=True)
