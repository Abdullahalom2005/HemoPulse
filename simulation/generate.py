import random,struct
from pathlib import Path
def generate(case,noise,seed=42,gain=16):
    rng=random.Random(seed)
    count={'burst':2000,'steady':10000}.get(case,240)
    gap={'burst':250,'low':1000}.get(case,500)
    truth=[]
    def jitter():return rng.randint(-noise,noise)
    def pack(a,b):return struct.pack('<HH',*[min(4095,max(0,round(x))) for x in (a,b)])
    quiet=b''.join(pack(512+jitter(),512+jitter()) for _ in range(8192))
    with Path('build/input.bin').open('wb') as f:
        for i in range(count):
            clog=case in ('clog','compound') and i>=count//2
            step=gap*(3 if clog else 1)
            offset=round(90*i/count) if case=='drift' else 0
            if offset or case=='fault':
                data=bytearray(b''.join(pack(512+offset+jitter(),4095 if case=='fault' else 512+jitter()) for _ in range(step)))
            else:
                j=rng.randrange(8192-step)*4
                data=bytearray(quiet[j:j+4*step])
            kind=2 if rng.random()<.24 else 1
            if case=='mixed':kind=i%7
            if case=='compound' and i%5==0:kind=3
            mean={'micro':67,'macro':115}.get(case,90)
            h=max(50,min(145,rng.gauss(mean,21 if case=='wide' else 6)))
            if kind==2:h=rng.uniform(2,19)
            if kind in (0,5,6):h=rng.uniform(26,40)
            ratio={0:.87,5:1.3,6:.55,2:1.15}.get(kind,.65)
            n=38 if clog else 20
            shape=[1-abs(2*j/n-1) for j in range(n+1)]
            if kind==3:shape=[min(1,j/10,(40-j)/10) for j in range(41)]
            if kind==4:shape=[max(0,1-min(abs(j-10),abs(j-22))/10) for j in range(33)]
            t=f.tell()//4+30
            for j,a in enumerate(shape):
                z=gain*a*h
                data[120+j*4:124+j*4]=pack(512+offset+z+jitter(),4095 if case=='fault' else 512+z*ratio+jitter())
            truth.append((t,kind,h))
            f.write(data)
    Path('build/truth.csv').write_text('sample,class,fL\n'+''.join(f'{t},{k},{h:.4f}\n' for t,k,h in truth))
    return truth
