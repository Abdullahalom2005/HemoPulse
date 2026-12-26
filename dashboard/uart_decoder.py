import binascii, subprocess, time
from pathlib import Path

def decode(data):
    rows=[]
    for i,line in enumerate(data.splitlines()):
        raw,crc=line.rsplit(b'*',1)
        if binascii.crc_hqx(raw,65535)!=int(crc,16):
            raise ValueError(f'Bad CRC in frame {i}')
        seq,key,*nums=raw.decode('ascii').split(',')
        if int(seq)!=i or len(nums)!={'S':11,'P':1,'F':3,'E':8,'H':3}.get(key):
            raise ValueError(f'Invalid frame {i}')
        rows.append([key,*map(int,nums)])
    if sum(r[0] in ('S','F') for r in rows)!=1:
        raise ValueError('Missing or repeated trailer')
    return rows

def flags(mask):
    names=['Impedance fault','Scatter fault','Impedance drift','Scatter drift',
           'Clog','Dilution suggested','Low MCV','High MCV','High RDW','Data loss',
           'Baseline recovery','Count without sizing','Waveform unavailable','Unreliable measurement',
           'Input error','Capture stalled']
    return ', '.join(name for i,name in enumerate(names) if mask&(1<<i)) or 'No flags'


def run_replay(name):
    binary=Path(__file__).resolve().parents[1]/'build'/(name+'.exe')
    before=time.perf_counter()
    proc=subprocess.run([binary,'build/input.bin'],capture_output=True,timeout=35)
    ms=(time.perf_counter()-before)*1000
    if proc.returncode not in (0,1):
        proc.check_returncode()
    rows=decode(proc.stdout)
    if any(r[0]=='F' for r in rows):
        if rows[-1][0]!='F' or any(r[0] in ('P','H') for r in rows):
            raise ValueError('Invalid fault output')
    else:
        proc.check_returncode()
    Path('build',name+'.uart').write_bytes(proc.stdout)
    return rows,ms
