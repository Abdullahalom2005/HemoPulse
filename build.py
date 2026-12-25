import subprocess as sp
from pathlib import Path
for directory in ('build','results'):
    Path(directory).mkdir(exist_ok=True)
def run(*args):
    sp.run(args,check=True)
flags=['-O2','-std=c11','-Ifirmware']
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
