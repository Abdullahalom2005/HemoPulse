import binascii, subprocess, time
from pathlib import Path

def decode_frames(data):
    """Parse individual frames only. Use decode() for complete replays."""
    rows=[]
    for i,line in enumerate(data.splitlines()):
        raw,crc=line.rsplit(b'*',1)
        if len(crc)!=4 or binascii.crc_hqx(raw,65535)!=int(crc,16):
            raise ValueError(f'Bad CRC in frame {i}')
        seq,key,*nums=raw.decode('ascii').split(',')
        if int(seq)!=i or len(nums)!={'S':11,'P':1,'F':3,'E':8,'H':3}.get(key):
            raise ValueError(f'Invalid frame {i}')
        rows.append([key,*map(int,nums)])
    return rows


def decode(data):
    rows=decode_frames(data)
    _validate_stream(rows)
    return rows


def _validate_stream(rows):
    """Check a complete replay, including the suffix beyond the S frame."""
    i=next((i for i,row in enumerate(rows) if row[0]!='E'),len(rows))
    if i==len(rows):
        raise ValueError('Missing trailer')
    summary=rows[i]
    if summary[0]=='F':
        if i+1!=len(rows):
            raise ValueError('Unexpected frames after fault')
        return
    if summary[0]!='S' or i+1>=len(rows) or rows[i+1][0]!='P':
        raise ValueError('Expected summary followed by platelet correction')
    if summary[4]!=i or summary[3]!=0:
        raise ValueError('Event total mismatch or reported data loss')

    # Mirror firmware/statistics.c. E carries no QC field. The current
    # classifier uses confidence 50 for recovered count-only cells, as
    # checked by tests/check_integration.py.
    accepted=[0,0]
    bins={}
    for j in range(i):
        _,_,kind,confidence,height,*_=rows[j]
        if kind not in (1,2,5) or not 0<height<256*65536:
            continue
        channel=0 if kind==1 else 1
        accepted[channel]+=1
        if confidence==50:
            continue
        key=(channel,height//65536)
        bins[key]=bins.get(key,0)+1
    if summary[6:8]!=accepted:
        raise ValueError('Accepted counts disagree with events')
    expected=[['H',k,b,n] for (k,b),n in sorted(bins.items())]
    if rows[i+2:]!=expected:
        raise ValueError('Incomplete or inconsistent histogram')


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
    if rows[-1][0]!='F':
        proc.check_returncode()
    Path('build',name+'.uart').write_bytes(proc.stdout)
    return rows,ms
