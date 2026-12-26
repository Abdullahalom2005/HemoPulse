"""Generate constant template weights offline, then compile the host experiment."""
import math
from pathlib import Path
import subprocess

root=Path(__file__).resolve().parents[1]
build=root/'build'
build.mkdir(exist_ok=True)
with (build/'templates.h').open('w') as out:
    print('static const int templates[][32]={', file=out)
    for width in range(16,33,2):
        for shape in range(3):
            values=[]
            for i in range(width):
                u=i/width
                peak=.32 if shape==1 else .5
                x=(u-peak)/(peak if u<peak else 1-peak)
                v=(math.exp(-4.5*x*x)-math.exp(-4.5))/(1-math.exp(-4.5))
                if shape==2:
                    v=math.sin(math.pi*u)**2
                values.append(round(256*v))
            print('{'+','.join(map(str,values))+'},',file=out)
    print('};',file=out)
parts='adaptive_dsp overlap channel_sync reconstruction dsp calibration classifier statistics anomaly uart'.split()
subprocess.run(['gcc','-Wall','-Wextra','-std=c11','-O2','-Ifirmware','-Ibuild',
                '-DRECONSTRUCT','-DDSP_EXPERIMENT','-DOVERLAP','-DAUTO_SYNC','-DSHARED_GUARD',
                'tests/reconstruct_host.c',*['firmware/'+p+'.c' for p in parts],
                '-o','build/reconstruct.exe'],cwd=root,check=True)
