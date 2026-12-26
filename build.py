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
if sys.argv[1:]==['--adaptive-replay']:
    opts=['-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC',
          '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
    units=['firmware/'+name+'.c' for name in
           'adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()]
    run('gcc',*flags,*opts,'firmware/main.c',*units,'-o','build/hp_adaptive_host.exe')
    run('gcc',*flags,*opts,'-DRTOS','-DHP_REPLAY_BATCH_ACK',
        '-DconfigTASK_NOTIFICATION_ARRAY_ENTRIES=2','-Ivendor/include','-Ivendor/win',
        'firmware/main.c',*units,'vendor/tasks.c','vendor/list.c','vendor/queue.c',
        'vendor/win/port.c','-lwinmm','-o','build/hp_adaptive_rtos.exe')
    run('size','build/hp_adaptive_host.exe','build/hp_adaptive_rtos.exe')
    sys.exit(0)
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
