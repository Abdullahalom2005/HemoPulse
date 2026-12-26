import binascii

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
