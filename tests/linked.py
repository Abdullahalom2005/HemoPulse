"""Link the static simulation firmware. Inspect the complete ARM image."""
import csv
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from build import RELEASE,OPTIONS,sources

def output(*args):
    return subprocess.check_output(args,cwd=ROOT,text=True)

def audit(core):
    dest=ROOT/'build'/core
    elf=dest.with_suffix('.elf')
    flags=['-std=c11','-O2','-mcpu='+core,'-mthumb','-mfloat-abi=soft',
           '-fdata-sections','-ffunction-sections','-ffreestanding',
           '-DARM_IMAGE','-DRTOS','-DHP_RELEASE',*OPTIONS,
           '-Ifirmware','-Ivendor/include','-Ivendor/arm']
    output('arm-none-eabi-gcc',*flags,'firmware/target/start.c','firmware/submission.c',
           *sources(RELEASE),'vendor/tasks.c','vendor/list.c','vendor/queue.c','vendor/arm/port.c',
           '-nostdlib','-Tfirmware/target/simulation.ld','-Wl,--gc-sections,-Map='+str(dest)+'.map',
           '-Wl,--start-group','-lgcc','-lc','-Wl,--end-group','-o',elf)
    listing=output('arm-none-eabi-objdump','-d',elf)
    names=output('arm-none-eabi-nm',elf)
    if re.search(r'\tv[a-z]+(?:\.|\s)',listing) or re.search(
            r'__aeabi_(?:[fd]|[uil]+2[fd])|__(?:add|sub|mul|div)(?:sf|df)3|\b(?:malloc|free|calloc|realloc)\b',names):
        raise ValueError('Review floating point or heap calls in '+core)
    for name in ['Pulse_ISR_Task','Classify_Task','Telemetry_Task','Clock_Task','xPortPendSVHandler']:
        if name not in names:raise ValueError('Missing '+name)
    text,data,bss=map(int,output('arm-none-eabi-size',elf).splitlines()[-1].split()[:3])
    stack=int(next(line.split()[0] for line in names.splitlines() if line.endswith(' _stack')),16)
    ram=stack-0x20000000
    if not 20000<ram<32768:raise ValueError('Unexpected SRAM extent')
    return core,text+data,data,bss,ram,32768-ram,2048

if __name__=='__main__':
    (ROOT/'build').mkdir(exist_ok=True)
    with (ROOT/'build/linked.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('core flash data zero_and_reserved ram slack msp_included'.split())
        for cpu in ('cortex-m4','cortex-m7'):
            row=audit(cpu)
            print(*row)
            w.writerow(row)
