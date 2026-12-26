import subprocess as sp
from pathlib import Path
for directory in ('build','results'):
    Path(directory).mkdir(exist_ok=True)
def run(*args):
    sp.run(args,check=True)
flags=['-O2','-std=c11','-Ifirmware']
# Optional desktop-only replay. Use separate executables and compile all
# kernel units with the same indexed notification configuration.
import sys
if sys.argv[1:] == ['--adaptive-independent']:
    # Replay files are preloaded on the desktop before the scheduler starts.
    opts=['-DHP_ADAPTIVE_INDEPENDENT','-DDSP_EXPERIMENT','-DDSP_FAST',
          '-DAUTO_SYNC','-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
    units=['firmware/'+name+'.c' for name in
           'main adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()]
    run('gcc',*flags,*opts,*units,'-o','build/hp_independent_host.exe')
    if sys.platform=='win32':
        run('gcc',*flags,*opts,'-DRTOS','-Ivendor/include','-Ivendor/win',*units,
            'vendor/tasks.c','vendor/list.c','vendor/queue.c','vendor/win/port.c',
            '-lwinmm','-o','build/hp_independent_rtos.exe')
    sys.exit(0)
if '--adaptive-independent' in sys.argv:
    raise SystemExit('Use --adaptive-independent alone')
if sys.argv[1:] in (['--adaptive-replay'], ['--adaptive-replay','--fast']):
    fast='--fast' in sys.argv
    stem='build/hp_adaptive_fast_' if fast else 'build/hp_adaptive_'
    host,rtos=stem+'host.exe',stem+'rtos.exe'
    opts=['-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC',
          '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
    if fast:
        opts.append('-DDSP_FAST')
    units=['firmware/'+name+'.c' for name in
           'adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()]
    run('gcc',*flags,*opts,'firmware/main.c',*units,'-o',host)
    run('gcc',*flags,*opts,'-DRTOS','-DHP_REPLAY_BATCH_ACK',
        '-DconfigTASK_NOTIFICATION_ARRAY_ENTRIES=2','-Ivendor/include','-Ivendor/win',
        'firmware/main.c',*units,'vendor/tasks.c','vendor/list.c','vendor/queue.c',
        'vendor/win/port.c','-lwinmm','-o',rtos)
    run('size',host,rtos)
    sys.exit(0)
if '--fast' in sys.argv or '--adaptive-replay' in sys.argv:
    raise SystemExit('Usage: python build.py --adaptive-replay [--fast]')
objects=[]
for part in 'dsp calibration classifier statistics anomaly uart acquisition ring_buffer'.split():
    obj='build/'+part+'.o'
    run('gcc',*flags,'-c','firmware/'+part+'.c','-o',obj)
    objects.append(obj)
for name in ('host','rtos','profile','stall'):
    args={'host':[], 'rtos':'-DRTOS -Ivendor/include -Ivendor/win vendor/tasks.c vendor/list.c vendor/queue.c vendor/win/port.c -lwinmm'.split(),
          'stall':['-DSTALL_TEST','tests/stall.c'],'profile':['tests/profile.c']}[name]
    run('gcc',*flags,*([] if name=='profile' else ['firmware/main.c']),*objects,*args,'-o','build/'+name+'.exe')
run('g++','-static','-O2','-std=c++11','-Ifirmware','model/model.cpp',*objects[:-2],'-o','build/model.exe')
run('size','build/rtos.exe')
run('build/stall.exe')
run('build/profile.exe')
