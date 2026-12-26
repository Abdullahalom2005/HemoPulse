import struct
def reference(data):
    bz=bs=512.
    u=v=0.
    pulse=[]
    for z,s in struct.iter_unpack('<HH',data):
        a,b=z-bz,s-bs
        x,y=(a+u)/2,(b+v)/2
        u,v=a,b
        if not pulse and x<10 and y<12:
            bz+=a/128
            bs+=b/128
        elif x<=4 and y<=5:
            if pulse:
                yield features(pulse)
                pulse=[]
        elif len(pulse)<96:
            pulse.append((x/16,y/16))
    if pulse:yield features(pulse)

def features(p):
    n=len(p)
    h=rise=low=0.
    for x,_ in p:
        if low<h:rise=max(rise,x-low)
        h=max(h,x)
        low=h if h==x else min(low,x)
    s=max(0,max(y for _,y in p))
    a=sum(max(0,x) for x,_ in p)/5
    k=0
    if 4<=n<96 and h and s:
        if n>=22 and rise>h/4:k=4
        elif n>=32 and a>4.6*h:k=3
        elif 22<=h<46:k=5 if s>h*(70953/65536) else 6 if s<h*(46460/65536) else 0
        elif h>=46:k=1
        elif h>=1:k=2
    return k,h,s,a,n/5,rise
