import support as r
from matrix import seeds
import numpy as np
cases={}
for w in (100,128,160,200):
    for offset in range(16):
        cases[f'rect-{w}-{offset}']=r.Q*(400+offset)+r.HIGH*w+r.Q*512
for spacing in (250,500):
    for seed in seeds:
        for amp in (0,8,12,16):
            i=np.arange(100000)
            shape=np.maximum(0,10-abs(i%spacing-(spacing//2+10)))
            bg=512+np.random.default_rng(seed).integers(-amp,amp+1,(len(i),2))
            sig=np.rint(shape[:,None]*np.array([144,93.6]))
            cases[f'step-{spacing}-{seed}-{amp}']=(bg+sig+40*(i[:,None]>=50000)).astype('<u2').tobytes()
cases['edge']=r.triangle(0,step=9,at=50270)
cases['noquiet']=(r.PAIR.pack(542,542)*4+r.Q*12)*128
with r.TemporaryDirectory() as tmp:
    table=r.host(r.Path(tmp),'block',cases)
    for k,(e,t,_) in table.items():
        print(k,*t,'events',len(e),'recovery',int(bool(t[1]&1024)),end=' ')
        r.require(t[0]=='F',k)
        if k.startswith('step'):
            spacing=int(k.split('-')[1])
            unknown=[x for x in e if 49999<=x[1]<=50004 and x[2]==0 and x[4]>0 and x[6]>0 and x[7]>0]
            starts={x[1] for x in e if x[2]==1}
            matched=sum(not starts.isdisjoint(range(i-9,i+10)) for i in range(spacing//2,100000,spacing))
            print("unknown",len(unknown),"matched",matched)
            if t[1]&1024:r.require(len(unknown)==1,k)
        elif k=='edge':
            print([x for x in e if 50235<=x[1]<=50280])
        else:
            if k=='noquiet':r.require(t[1]==65536,k)
            print()
