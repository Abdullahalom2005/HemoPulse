"""Floating-point oracle for aligned or delayed ADC input at nominal gain.

Independent of firmware, generated coefficient files, event labels and test generators.
Templates use analytic functions. A Gram-Schmidt projection separates amplitudes.
"""
from collections import deque
from functools import lru_cache
from math import cos, exp, tau
from statistics import median
from struct import iter_unpack


class Channel:
    def __init__(self):
        self.base, self.noise = 512., 3.
        self.raw = deque([512]*3, 3)
        self.history = deque([0.]*4, 4)
        self.smooth = self.threshold = self.stuck = 0

    def update(self, raw, shared):
        self.stuck = self.stuck+1 if self.raw[-1]==raw else 0
        self.raw.append(raw)
        mid = median(self.raw)-self.base
        centre = self.raw[1]-self.base
        self.peak = mid if centre-mid > 4*self.noise+4+max(mid,0)/4 else centre
        self.history.append(mid)
        self.smooth = sum(self.history)/4
        self.threshold = max(8, 1.5*self.noise+2, 8+3*shared)

    def quiet(self):
        bound = 4*self.noise+4
        clipped = max(-bound,min(bound,self.raw[-1]-self.base))
        self.base += clipped/128
        self.noise = min(64.,self.noise+(abs(clipped)-self.noise)/64)


def estimate(window, bases, previous):
    channels = []
    for values,base in zip(zip(*window),bases):
        residual = [median(values[i:i+3])-int(base) for i in range(62)]
        channels.append(residual)
    a,b = channels
    if max(a)<240 or max(b)<120 or a[51]>max(a)/5 or b[-1]>max(b)/5:
        return previous
    u,v=max(a),max(b)
    cost = [sum(abs(x/u-y/v) for x,y in zip(a[:52],b[j:])) for j in range(11)]
    return cost.index(min(cost)) if min(cost)<=5 else previous


def windows(data):
    z,s=Channel(),Channel()
    samples=deque(maxlen=64)
    lag=target=flags=0
    shared=0.
    buf=[]
    due=-1
    for t,(a,b) in enumerate(iter_unpack('<HH',data)):
        if not 0<a<4095: flags|=1
        if not 0<b<4095: flags|=2
        if abs(z.base-512)>64: flags|=4
        if abs(s.base-512)>64: flags|=8
        a,b=min(a,4095),min(b,4095)
        samples.append((a,b))
        if not buf:
            x,y=a-z.base,b-s.base
            if max(abs(x),abs(y))<=24:
                v=min(abs(x),abs(y))*(1 if x*y>=0 else -1)
                shared+=(v-shared)/128
        if t==due:
            target=estimate(list(samples),bases,target)
        elif t>due and t>=8 and a-int(z.base)>180:
            due=t+55
            bases=z.base,s.base
        if not buf and abs(z.smooth)<z.threshold and abs(s.smooth)<s.threshold and abs(a-z.base)<z.threshold:
            lag=target
        z.update(samples[-1-lag][0],shared)
        s.update(b,shared)
        if z.stuck>=5000:flags|=1
        if s.stuck>=5000:flags|=2
        level=(z.smooth/z.threshold,s.smooth/s.threshold)
        if len(buf)>=2 and max(level)<=.5:
            yield start,buf,max(z.noise,s.noise),flags,False
            buf=[]
        elif len(buf)>=2 or min(level)>=1:
            if not buf:start=max(0,t-lag-2)
            if len(buf)<96:buf.append((max(z.peak,0),max(s.peak,0),z.smooth))
        else:
            buf=[]
            z.quiet()
            s.quiet()
    if len(buf)>=2:
        yield start,buf,max(z.noise,s.noise),flags,True


def basis(width,family):
    for i in range(width):
        u=i/width
        if family==2:
            yield (1-cos(tau*u))/2
        else:
            c=.32 if family else .5
            r=(u-c)/(c if u<c else 1-c)
            yield (exp(-4.5*r*r)-exp(-4.5))/(1-exp(-4.5))


def dot(x,y):
    return sum(map(float.__mul__,x,y))


@lru_cache(maxsize=4)
def designs(n):
    result=[]
    for width in range(16,33,2):
        for family in range(3):
            kernel=list(basis(width,family))
            def col(start):
                return [kernel[i-start] if 0<=i-start<width else 0. for i in range(n)]
            for start in range(-7,1):
                a=col(start)
                aa=dot(a,a)
                if aa==0:continue
                for gap in [0,*range(4,width)]:
                    if not n-9<=start+width+gap<=n+4:continue
                    b=col(start+gap) if gap else [0.]*n
                    proj=dot(a,b)/aa
                    v=[y-proj*x for x,y in zip(a,b)]
                    vv=dot(v,v)
                    if gap and (vv<=0 or vv<dot(b,b)/12):continue
                    result.append((width,start,gap,sum(kernel),a,aa,v,vv or 1,proj))
    return result


def fit(z,s,rise):
    n=len(z)
    if not 10<=n<=56 or max(z)<25:return
    single=best=float('inf')
    power=dot(z,z)+dot(s,s)
    for width,start,gap,area,a,aa,v,vv,proj in designs(n):
        cost=power
        amps=[]
        for signal in (z,s):
            x,y=dot(a,signal)/aa,dot(v,signal)/vv
            amps.append((x-y*proj,y))
            cost-=aa*x*x+vv*y*y
        if not gap:
            single=min(single,cost)
        elif min(amps[0])>=24 and min(amps[1])>=16 and cost<best:
            best=cost
            chosen=width,start,gap,area,amps
    if best>160*n or best*3>=single or single-best<400:return
    width,start,gap,area,(h,scatter)=chosen
    ratios=[y/x for x,y in zip(h,scatter)]
    if rise<max(z)/8 and min(ratios)>=.98*max(ratios):return
    small=h.index(min(h))
    if min(h)*4<max(h) and (ratios[small]<=1 or ratios[1-small]>=.75):return
    if start+width//3<0 or start+gap+width//2>=n:return
    return [(j*gap,h[j],scatter[j],area*h[j],width,0.) for j in range(2)]


def envelope(values):
    padded=[values[0],*values,values[-1]]
    return [(a+2*b+c)/4 for a,b,c in zip(padded,padded[1:],padded[2:])]


def splits(z,s):
    u,v=envelope(z),envelope(s)
    peaks=[i for i in range(len(z)-1) if u[i]>=16 and (not i or u[i]>=u[i-1]) and u[i]>u[i+1]]
    def cuts(require):
        edges=[0]
        if not peaks:return []
        a=peaks[0]
        for b in peaks[1:]:
            if b-a>=7:
                k=min(range(a+1,b),key=u.__getitem__)
                h=min(u[a],u[b])
                sc=min(v[a],v[b])
                if min(k-a,b-k)>=2 and h>=16 and sc>=12 and h-u[k]>=9 and sc-v[k]>=7:
                    ratios=v[a]/u[a],v[b]/u[b]
                    diff=1-min(ratios)/max(ratios)
                    limit=.75 if diff>.25 else .35
                    if (not require or diff>(.025 if h>240 else .0625)) and max(u[k]/h,v[k]/sc)<=limit:
                        if len(edges)==3 or min(k+1-edges[-1],len(z)-k-1)<4:return []
                        edges.append(k+1)
                        a=b
                        continue
            if u[b]>u[a]:a=b
        return edges if len(edges)>1 else []
    edges=cuts(False) if 11<=len(z)<96 else []
    if len(edges)==2:edges=cuts(True)
    return edges


def rebound(y):
    high=low=y[0]
    rise=0.
    for x in y[1:]:
        if low<high:rise=max(rise,x-low)
        if x>=high:high=low=x
        else:low=min(low,x)
    return rise


def residual_pair(z,s,rise,noise):
    peak=z.index(max(z))
    if not 12<=len(z)<=56 or z[peak]<736 or rise>z[peak]/8:return
    flank=[j for j in range(peak) if .2*z[peak]<=z[j]<=.6*z[peak]]
    if not flank:return
    slope=sum(s[j] for j in flank)/sum(z[j] for j in flank)
    if not .5<=slope<=.75:return
    residual=[b-slope*a for a,b in zip(z,s)]
    k=max(range(peak,len(z)),key=residual.__getitem__)
    if k-peak<2 or k+2>=len(z) or residual[k]<max(16,6*noise):return
    tail={}
    for j in range(1,len(z)-1):
        x=sum(residual[j-1:j+2])/2+residual[j]/2
        if x< -10*noise-8:return
        tail[j]=min(z[j],x) if x>=max(4*noise,residual[k]/5) else 0
    h=max(tail.values())
    main=max(z[j]-x for j,x in tail.items())
    area=sum(tail.values())
    if not (32<=h<352 and main>=736 and 4*h<=area<=17*h and area<sum(z)):return
    support=[j for j,x in tail.items() if x]
    if support[0]<k<support[-1]:
        return [(0,main,main*slope,sum(z)-area,len(z),0),
                (k-peak,h,h*(slope+.5),area,support[-1]-support[0]+1,0)]


def reconstruct(buf,incomplete,noise):
    z,s,y=map(list,zip(*buf))
    edges=[] if incomplete else splits(z,s)
    if edges:
        parts=[]
        for i,j in zip(edges,edges[1:]+[len(z)]):
            shape=envelope(z[i:j])
            shape[0]=z[i]
            parts.append((i,max(z[i:j]),max(s[i:j]),sum(z[i:j]),j-i,rebound(shape)))
        return 1,parts
    rise=rebound(y)
    if not incomplete:
        parts=fit(list(map(float,z)),list(map(float,s)),rise)
        if parts:return 2,parts
        parts=residual_pair(z,s,rise,noise)
        if parts:return 3,parts
    return 0,[(0,max(z),max(s),sum(z),len(z),rise)]


def oracle(data):
    for start,buf,noise,flags,unfinished in windows(data):
        method,parts=reconstruct(buf,unfinished,noise)
        for offset,h,s,area,n,rise in parts:
            snr=min(h,s)/max(1,noise)
            score=100-(60 if snr<4 else 20 if snr<7 else 0)
            if h>4*s or s>3*h:score-=65
            if flags&12:score-=15
            if not method and n>=22 and rise>h/4:score-=55
            if flags&3 or unfinished or n>=96 or n<4 or max(h,s)>=4096:score=0
            if n<4 or n>=96 or not h or not s:k=0
            elif n>=22 and rise>h/4:k=4
            elif n>=32 and area>23*h:k=3
            elif 352<=h<736:k=5 if s>h*(70953/65536) else 6 if s<h*(46460/65536) else 0
            else:k=1 if h>=736 else 2 if h>=16 else 0
            if score<60 and k!=4:k=0
            yield (start+offset,k,method,max(score,0),h/16,s/16,area/80,n/5,rise/16)
