import binascii, subprocess, time
from pathlib import Path

def decode(data,strict=False):
    rows=[]
    for i,line in enumerate(data.splitlines()):
        raw,crc=line.rsplit(b'*',1)
        if len(crc)!=4:raise ValueError('Truncated CRC')
        if binascii.crc_hqx(raw,65535)!=int(crc,16):
            raise ValueError(f'Bad CRC in frame {i}')
        seq,key,*nums=raw.decode('ascii').split(',')
        if int(seq)!=i or len(nums)!={'S':11,'P':1,'F':3,'E':8,'E2':9,'H':3,'T':2}.get(key):
            raise ValueError(f'Invalid frame {i}')
        if key=='E2':
            if not 0<=int(nums[-1])<=65535:raise ValueError('Invalid event quality')
            key='E'
        rows.append([key,*map(int,nums)])
    totals=rows.pop()[1:] if rows and rows[-1][0]=='T' else None
    start=next((i for i,r in enumerate(rows) if r[0]!='E'),len(rows))
    tail=rows[start:]
    if not tail or tail[0][0] not in ('S','F'):
        raise ValueError('Missing run status')
    if tail[0][0]=='F':
        if totals is not None or len(tail)!=1:
            raise ValueError('Unexpected data after failure')
    elif len(tail)<2 or tail[1][0]!='P' or any(r[0]!='H' for r in tail[2:]):
        raise ValueError('Incomplete or repeated summary')
    for row in rows[:start]:
        if not 0<=row[2]<=6 or not 0<=row[3]<=100:
            raise ValueError('Invalid class or confidence')
    seen=set()
    for _,channel,index,count in tail[2:]:
        if channel not in (0,1) or not 0<=index<256 or count<=0 or (channel,index) in seen:
            raise ValueError('Invalid histogram')
        seen.add((channel,index))
    if tail[0][0]=='S' and (strict or totals is not None):
        if totals is None or start!=tail[0][4]:
            raise ValueError('Missing completion or inconsistent event count')
        actual=[sum(h[3] for h in tail[2:] if h[1]==k) for k in (0,1)]
        if actual!=totals:raise ValueError('Incomplete histogram')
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
    rows=decode(proc.stdout,strict=name in ('hemopulse','replay','behavior'))
    if rows[-1][0]!='F':
        proc.check_returncode()
    Path('build',name+'.uart').write_bytes(proc.stdout)
    return rows,ms
