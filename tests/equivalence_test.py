"""Replay the current build/input.bin and compare decoded payloads."""
from bench import run, generate
from pathlib import Path

def check():
    if not Path('build/input.bin').exists():
        generate('mixed', 2)
    def payload(name):
        rows, _ = run(name)
        return [r[:2]+r[3:] if r[0] in ('S','F') else r for r in rows]
    host = payload('host')
    assert host == payload('model') == payload('rtos')
    print(len(host), 'frames agree apart from scheduler-dependent queue depth')

if __name__ == '__main__':
    check()
