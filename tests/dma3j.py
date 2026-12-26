"""Check opt-in adaptive file replay. Run build.py --adaptive-replay first.
No hardware timing claim. Uses the synchronous replay for valid payloads only.
"""
import argparse, binascii, random, struct, tempfile
from pathlib import Path
import subprocess as sp

def stream(n,spacing,offset,pair):
    def sample(i):
        if not pair:
            return (1440,936)
        a,b=max(0,8-abs(i-7)),max(0,8-abs(i-21))
        return (80*(a+b),50*a+90*b)
    data=bytearray(struct.pack("<HH",512,512)*(offset+n*spacing+128))
    for j in range(n):
        for i in range(30 if pair else 20):
            z,s=sample(i)
            struct.pack_into("<HH",data,4*(offset+j*spacing+i),512+z,512+s)
    return data

def frames(p):
    if p.returncode not in (0,1):
        raise ValueError(f"exit {p.returncode}, stderr={p.stderr[-240:]!r}")
    rows=[]
    for i,line in enumerate(p.stdout.splitlines()):
        raw,star,crc=line.partition(b"*")
        if not star or crc.upper()!=b"%04X"%binascii.crc_hqx(raw,65535):
            raise ValueError(f"CRC failure {i}")
        seq,kind,*values=raw.decode("ascii").split(",")
        if seq!=str(i) or len(values)!={"E":8,"F":3,"S":11,"H":3,"P":1}.get(kind):
            raise ValueError(f"frame {i} mismatch")
        rows.append((kind,tuple(map(int,values))))
    return rows

def normalized(rows):
    return [(k,v[:1]+v[2:] if k=="S" else v) for k,v in rows]

def cases(long):
    quiet=struct.pack("<HH",512,512)
    high=struct.pack("<HH",1952,1472)
    delayed=b"".join(high if 40<=i%240<60 and i//240<16+(b==2) else quiet
                     for b in range(3) for i in range(4096))
    yield "fifo49",delayed,49,0
    yield "one-quiet",quiet,0,0
    yield "quiet",quiet*4096,0,0
    yield "doublets",stream(49,250,245,True),98,0
    yield "active-EOF",quiet*30+high*20+quiet*456+high*9,1,16384
    for delta in (20,70,100,200):
        for mid in (False,True):
            rng=random.Random(731)
            buf=bytearray()
            for t in range(100000):
                h=50<=t%500<70
                b=512+delta*(t>=(50060 if mid else 49800))
                buf.extend(struct.pack("<HH",b+1440*h+rng.randint(-1,1),b+936*h+rng.randint(-1,1)))
            yield f"step-{delta}-"+("mid" if mid else "gap"),buf,200 if delta<200 else 100,57344 if delta==200 else 0
    rng=random.Random(44)
    buf=b"".join(struct.pack("<HH",512+1440*(30<=i%500<50)+rng.randint(-2,2),4095)
                 for i in range(120000))
    yield "dead-Ch2",buf,0,57346
    if long:
        for n,gap in [(10000,500),(2000,250)]:
            yield f"long-{n}",stream(n,gap,30,False)[:4*n*gap],n,0

    yield "empty",b"",0,16384
    prefix=quiet*30+high*20
    for tail in (1,2,3):
        yield f"tail-{tail}",prefix+quiet*(4096-50)+quiet[:tail],1,16384
        yield f"fragment-{tail}",quiet[:tail],0,16384
    for i in (0,255,256,257,511,512,4095,4096,4097):
        for mask in (1,2,3):
            bad=struct.pack("<HH",65535 if mask&1 else 512,4096 if mask&2 else 512)
            before=prefix+quiet*(i-60)+high*10 if i else b""
            yield f"bad-{i}-{mask}",before+bad+quiet*50+prefix+quiet*50,int(bool(i)),16384|mask
    yield "exact",stream(2048,250,30,False)[:512000*4],2048,0

def require(ok,message):
    if not ok:raise ValueError(message)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--long',action='store_true')
    ap.add_argument('--trials',type=int,default=1)
    ap.add_argument('--fast',action='store_true',help='test separate DSP_FAST binaries against standard arithmetic')
    args=ap.parse_args()
    stem='hp_adaptive_fast_' if args.fast else 'hp_adaptive_'
    print('Testing',stem+'{host,rtos}.exe',flush=True)
    if args.trials<1:ap.error('trials must be positive')
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/'adc.bin'
        ref=Path(tmp)/'oracle.exe'
        modules=['firmware/'+x+'.c' for x in
                 'adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()]
        sp.run(['gcc','-O2','-std=c11','-Ifirmware','-DDSP_EXPERIMENT','-DAUTO_SYNC',
                '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3','tests/dsp_replay.c',*modules,'-o',ref],check=True)
        def oracle(data):
            src.write_bytes(data)
            return frames(sp.run([ref,src],capture_output=True,check=True,timeout=60))
        q=struct.pack('<HH',512,512)
        first=oracle(q*30+struct.pack('<HH',1952,1472)*20+q*200)[0]
        require(first[0]=='E','missing prefix control')
        checks=0
        for name,data,n,bits in cases(args.long):
            src.write_bytes(data)
            expected=None if bits else normalized(oracle(data))
            host=None
            for mode in ('host','rtos'):
                for trial in range(args.trials if mode=='rtos' else 1):
                    exe=Path('build')/(stem+mode+'.exe')
                    p=sp.run([exe,src],capture_output=True,timeout=240)
                    rows=frames(p)
                    info=f'{name} {mode} trial={trial+1} rc={p.returncode} stderr={p.stderr[-200:]!r} tail={rows[-2:]}'
                    require(p.returncode==int(bool(bits)),info)
                    require(len(rows)>n and all(k=='E' for k,_ in rows[:n]) and
                            all(k!='E' for k,_ in rows[n:]),info)
                    key,v=rows[n]
                    peak=v[1]
                    require(peak<=128 and v[2]==0 and p.stderr.decode().strip()==
                            f'ADAPT skip=0 cap=0 tx=0 total={n} peak={peak}',info)
                    if bits:
                        require(key=='F' and v[0]==bits and len(rows)==n+1,info)
                        if n==1:require(rows[0]==first,info)
                    else:
                        require(key=='S' and normalized(rows)==expected,info)
                        if name.startswith('step-'):require(v[5]==200-int(name.endswith('mid')),info)
                        if name.startswith('long-') or name in ('fifo49','exact'):require(v[5]==n,info)
                    if mode=='host':host=rows
                    else:require(host==rows,info)
                    checks+=1
            if not name.startswith('bad-'):print(name,n,key,v[0],peak,'PASS',flush=True)
        print(checks,'adaptive replay checks passed including 27 malformed ADC fixtures. No timing claim.')

if __name__=='__main__':main()
