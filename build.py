"""HemoPulse build entry point. The default remains the reference pipeline."""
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


ADAPTIVE = ['DSP_EXPERIMENT','AUTO_SYNC','SHARED_GUARD','OVERLAP','WAVE_SLOTS=3']
ADAPTIVE_UNITS = sources(['adaptive_dsp','channel_sync','overlap'] + COMMON + ['ring_buffer'])


def adaptive_independent():
    # Replay files are preloaded on the desktop before the scheduler starts.
    opts = ['-D'+d for d in ['HP_ADAPTIVE_INDEPENDENT','DSP_FAST', *ADAPTIVE]]
    units = ['firmware/main.c', *ADAPTIVE_UNITS]
    run('gcc', *BASE, *opts, *units, '-o', 'build/hp_independent_host.exe')
    if sys.platform == 'win32':
        run('gcc', *BASE, *opts, *units, *RTOS, '-o', 'build/hp_independent_rtos.exe')


def adaptive_replay(fast):
    stem = 'build/hp_adaptive_fast_' if fast else 'build/hp_adaptive_'
    host, rtos = stem+'host.exe', stem+'rtos.exe'
    defines = ['HP_ADAPTIVE_REPLAY', *ADAPTIVE, *(['DSP_FAST'] if fast else [])]
    opts = ['-D'+d for d in defines]
    units = ['firmware/main.c', *ADAPTIVE_UNITS]
    run('gcc', *BASE, *opts, *units, '-o', host)
    if sys.platform != 'win32':
        return
    run('gcc', *BASE, *opts, '-DHP_REPLAY_BATCH_ACK',
        '-DconfigTASK_NOTIFICATION_ARRAY_ENTRIES=2', *units, *RTOS, '-o', rtos)
    run('size', host, rtos)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', nargs='?', default='reference',
                        choices=['reference','integrated','fast','dsp','research','verify'])
    parser.add_argument('--adaptive-independent', action='store_true')
    parser.add_argument('--adaptive-replay', action='store_true')
    parser.add_argument('--fast', action='store_true', help='with --adaptive-replay')
    args = parser.parse_args()
    target = args.target
    if args.adaptive_independent and args.adaptive_replay:
        parser.error('choose one adaptive option')
    if args.fast and not args.adaptive_replay:
        parser.error('--fast requires --adaptive-replay')
    if (args.adaptive_independent or args.adaptive_replay) and target != 'reference':
        parser.error('adaptive options cannot be combined with a target')
    for directory in ('build','results'):
        (ROOT/directory).mkdir(exist_ok=True)
    if args.adaptive_independent:
        return adaptive_independent()
    if args.adaptive_replay:
        return adaptive_replay(args.fast)
    if target in ('reference','verify'):
        reference()
    if target in ('integrated','verify'):
        combined('integrated', 'BATCH_REPLAY')
    if target in ('fast','verify'):
        combined('integrated_fast', 'BATCH_REPLAY','DSP_FAST')
    if target in ('dsp','verify'):
        diagnostics()
    if target in ('research','verify'):
        run(sys.executable,'tests/build_reconstruction.py')
    if target=='verify':
        for script in ('check_integration','check_classifier','gate_limit','common_steps',
                       'review_dsp','review_asymmetric','recovery_noise','check_dsp','verify_reconstruction'):
            print('Checking',script,flush=True)
            run(sys.executable,f'tests/{script}.py')
        print('All integration and regression checks passed.')


if __name__=='__main__':
    main()
