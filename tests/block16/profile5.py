import support as r
from support import require
def main():
    cases=dict(r.fixtures())
    cases['dense']=bytes(r.stream(128,250,30,False)[:128000])
    for amp in (8,12,16):
        rng=r.random.Random(44)
        cases['dense'+str(amp)]=b''.join(r.struct.pack('<H',x+rng.randint(-amp,amp)) for x, in r.struct.iter_unpack('<H',cases['dense']))
    cases['ramp']=b''.join(r.PAIR.pack(512+i//64,512+i//64) for i in range(4096))
    cases['taper']=r.Q*400+b''.join(r.PAIR.pack(512+24*j,512+16*j) for j in [*range(50),*range(50,0,-1)])+r.Q*1548
    for width in (100,128,160,200):cases['rect'+str(width)]=r.Q*400+r.HIGH*width+r.Q*(1648-width)
    cases['noquiet']=(r.PAIR.pack(542,542)*4+r.Q*12)*128
    for amp in (0,12,16):
        rng=r.random.Random(44)
        cases["step20k"+str(amp)]=b"".join(r.struct.pack("<H",x+40*(i>=2048)+rng.randint(-amp,amp)) for i,(x,) in enumerate(r.struct.iter_unpack("<H",cases["dense"][:16384])))
    more=dict(r.additional())
    more['step40n12']=r.triangle(12,step=40)
    directed=list(r.directed())
    print("mode case events trailer flags high recovered cap_I_pair L2_I_event maxCap_I maxCombined_I cpu_pct max_us")
    with r.TemporaryDirectory() as d:
        folder=r.Path(d)
        for mode in ('old','slow','block'):
            table=r.host(folder,mode,{**cases,**more,**{k:v for k,v,_ in directed}})
            for name,_,mask in directed:
                t=table[name][1]
                require(t[1]&mask==mask and t[0]==('F' if mask else 'S'),(mode,name,t))
            print(mode,'directed',len(directed))
            for name in more:
                e,t,_=table[name]
                if name=='step9edge':print(mode,'edge event', [x for x in e if 50235<=x[1]<=50280])
                print(mode,name,'missedRBC',r.missed([x for x in e if x[2]==1]),'E',len(e),'flags',t[:2])
                if t[1]&1024:
                    require(t[0]=='F' and any(x[2]==0 and x[4]>0 for x in e),'missing unknown')
            r.build(folder,mode)
            for name,data in cases.items():
                e,t,_=table[name]
                if name=='step9edge':print(mode,'edge event', [x for x in e if 50235<=x[1]<=50280])
                a,b=r.measure(folder,data,table[name])
                worst=max(x+y for x,y in zip(a,b))
                cpu=100*(sum(a)+sum(b))/len(a)/16384
                if t[1]&1024:
                    require(t[0]=='F' and any(x[2]==0 and x[7]>0 for x in e),'missing recovery')
                print(mode,name,len(e),*t[:2],int(bool(t[1]&65536)),int(bool(t[1]&1024)),
                      round(sum(a)/len(a)/256,3),round(sum(b)/len(e),2) if e else '-',max(a),worst,round(cpu,3),round(worst/320,3))
                if name.startswith('dense'):
                    print('20k estimate within limits',cpu<=70 and worst<=16384)
if __name__=='__main__':main()
