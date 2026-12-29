"""HemoPulse build entry point. Build the PS01 submission by default."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
COMMON = 'dsp calibration classifier statistics anomaly uart'.split()
BASE = ['-O2', '-std=c11', '-Ifirmware']
RTOS = ('-DRTOS -Ivendor/include -Ivendor/win vendor/tasks.c vendor/list.c '
        'vendor/queue.c vendor/win/port.c -lwinmm').split()


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def sources(names):
    return [f'firmware/{name}.c' for name in names]


def reference():
    objects = []
    for name in COMMON + ['acquisition', 'ring_buffer']:
        obj = f'build/{name}.o'
        run('gcc', *BASE, '-c', f'firmware/{name}.c', '-o', obj)
        objects.append(obj)
    for name, extra in [('host', []), ('rtos', RTOS), ('stall', ['-DSTALL_TEST','tests/stall.c'])]:
        run('gcc', *BASE, 'firmware/main.c', *objects, *extra, '-o', f'build/{name}.exe')
    run('gcc', *BASE, 'tests/profile.c', *objects, '-o', 'build/profile.exe')
    run('g++', '-static', '-O2', '-std=c++11', '-Ifirmware', 'model/model.cpp',
        *objects[:len(COMMON)], '-o', 'build/model.exe')
    run('size', 'build/rtos.exe')
    run('build/stall.exe')
    run('build/profile.exe')


def compile_c(name, main, units, defines=()):
    run('gcc', *BASE, '-Wall', '-Wextra', *['-D'+d for d in defines],
        main, *sources(units), '-o', f'build/{name}.exe')


def replay(name, *, sync=False, guard=False, overlap=False, extra=()):
    units = COMMON + ['ring_buffer', 'adaptive_dsp']
    defines = ['DSP_EXPERIMENT', *extra]
    if sync:
        units.append('channel_sync')
        defines.append('AUTO_SYNC')
    if guard:
        defines.append('SHARED_GUARD')
    if overlap:
        units.append('overlap')
        defines.append('OVERLAP')
    compile_c(name, 'tests/dsp_replay.c', units, defines)


def combined(name, *extra):
    replay(name, sync=True, guard=True, overlap=True, extra=extra)


RELEASE = COMMON + ['ring_buffer','adaptive_dsp','channel_sync','overlap']
OPTIONS = ['-D'+key for key in 'DSP_EXPERIMENT AUTO_SYNC SHARED_GUARD OVERLAP DSP_FAST SUBMISSION'.split()]


def submission():
    units, flags = RELEASE, OPTIONS + ["-DHP_RELEASE","-O3"]
    objects = []
    for name in units:
        obj = f'build/release_{name}.o'
        run('gcc', *BASE, *flags, '-Wall', '-Wextra', '-fstack-usage', '-c',
            f'firmware/{name}.c', '-o', obj)
        objects.append(obj)
    run('gcc', *BASE, *flags, '-DBATCH_REPLAY', 'tests/dsp_replay.c', *objects,
        '-o','build/replay.exe')
    run('gcc', *BASE, *flags, 'firmware/submission.c', *objects, *RTOS, '-o','build/hemopulse.exe')
    run('g++','-static','-O2','-std=c++11','-Ifirmware',*flags,'model/adaptive.cpp',
        *objects,'-o','build/behavior.exe')
    run('size','build/hemopulse.exe')
    run('gcc',*BASE,'tests/dma_contract.c','-o','build/dma_contract.exe')
    run('build/dma_contract.exe')
    run('gcc',*BASE,*flags,'tests/wrap.c',*[o for o in objects if not o.endswith('_adaptive_dsp.o')],
        '-o','build/wrap.exe')
    run('build/wrap.exe')


def diagnostics():
    compile_c('baseline', 'firmware/main.c', COMMON+['acquisition','ring_buffer'])
    replay('adaptive')
    replay('trace', extra=['DSP_TRACE'])
    replay('auto', sync=True)
    replay('sync_log', sync=True, extra=['SYNC_LOG'])
    replay('guard', sync=True, guard=True)
    combined('overlap')
    for slots, owner, contract, delays in [(1,'overlap_owner','classifier_contract',[None,'delayed']),
                                           (3,'owner3','waves',['256','512','4096'])]:
        define = f'WAVE_SLOTS={slots}'
        compile_c(owner, 'tests/overlap_owner.c', ['overlap'], [define])
        run(f'build/{owner}.exe')
        compile_c(contract, 'tests/classifier_contract.c',
                  COMMON+['adaptive_dsp','overlap','ring_buffer'], [define,'DSP_EXPERIMENT','OVERLAP'])
        for delay in delays:
            run(f'build/{contract}.exe', *([delay] if delay else []))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', nargs='?', default='submission',
                        choices=['judge','package','check','demo','cost','submission','reference','integrated','fast','dsp','research','verify'])
    target = parser.parse_args().target
    if not __debug__:raise SystemExit('Use python without -O for verification')
    for directory in ('build','results'):
        (ROOT/directory).mkdir(exist_ok=True)
    if target=='package':
        run(sys.executable,'tests/package.py')
    if target=='judge':
        run(sys.executable,'build.py','check')
        run(sys.executable,'simulation/train_classifier.py')
        run(sys.executable,'build.py','cost')
        run(sys.executable,'tests/budget.py')
    if target=='cost':
        run(sys.executable,'tests/cost.py')
        run(sys.executable,'tests/linked.py')
    if target=='demo':
        submission()
        run(sys.executable,'dashboard/dashboard.py','--pipeline','hemopulse')
    if target in ('submission','check','verify'):
        submission()
    if target in ('reference','verify'):
        reference()
    if target in ('integrated','verify'):
        combined('integrated', 'BATCH_REPLAY')
    if target in ('fast','check','verify'):
        combined('integrated_fast', 'BATCH_REPLAY','DSP_FAST')
    if target in ('dsp','verify'):
        diagnostics()
    if target in ('research','verify'):
        run(sys.executable,'tests/build_reconstruction.py')
    if target in ('check','verify'):
        run(sys.executable,'tests/review.py')
    if target=='check':
        run(sys.executable,'tests/submission.py')
    if target=='verify':
        if not __debug__:raise SystemExit('Verification requires enabled assertions')
        for script in ('submission','check_integration','check_classifier','gate_limit','common_steps',
                       'review_dsp','review_asymmetric','recovery_noise','check_dsp','verify_reconstruction'):
            print('Checking',script,flush=True)
            run(sys.executable,f'tests/{script}.py')
        print('All integration and regression checks passed.')


if __name__=='__main__':
    main()
