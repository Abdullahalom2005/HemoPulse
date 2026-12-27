import numpy as np
import csv,sys,subprocess as sp,tempfile
from pathlib import Path
D=Path(__file__).resolve().parent
F=Path.cwd()/'firmware'
seeds=[118901,327493,511787,879223]
sys.path.insert(0,str(F.parent/"dashboard"))
from uart_decoder import decode
ref="--reference" in sys.argv
def run(folder,g,x):
    x.astype('<u2').tofile(folder/'input')
    proc=sp.run([folder/'q.exe',str(g)],cwd=folder,capture_output=True)
    data=proc.stdout
    frames=[row for row in decode(data) if row[0]!='E']
    if proc.returncode!=int(frames[0][0]=='F') or (frames[0][0]=='F' and len(frames)!=1):
        raise RuntimeError((proc.returncode,frames))
    if frames[0][1]&65536 and frames[0][0]!='F':raise RuntimeError('noise leaked')
    frame=[None,*frames[0]]
    a=np.fromfile(folder/'events',dtype='<i4').reshape(-1,8)
    return a,frame[1],int(frame[2])
def matrix(folder):
    sp.run(['gcc','-O2','-std=c11','-I'+str(F),*[D/(n+'.c') for n in ('quality','calibrated')],
            *(['-DREFERENCE',F/'acquisition.c'] if ref else [D/'detector.c']),
            *[F/(n+'.c') for n in ('statistics','anomaly','classifier','ring_buffer','uart')],'-o',folder/'q.exe'],check=True,cwd=folder)
    peaks=np.arange(260,100000,500)
    h=np.maximum(0,10-abs(np.arange(100000)%500-260))[:,None]/10
    for dist,levels in [('uniform',range(1,21)),('gauss',[2,4,6,8,10])]:
        for n in levels:
            for seed in seeds:
                rng=np.random.default_rng(seed)
                bg=512+(rng.integers(-n,n+1,(100000,2)) if dist=='uniform' else np.rint(rng.normal(0,n,(100000,2))))
                for g in (12,14,16):
                    blank,bt,bf=run(folder,g,bg)
                    for kind,v,ratio in ((1,90,.65),(2,2,1.15)):
                        a,t,f=run(folder,g,bg+np.rint(h*g*v*np.array([1,ratio])))
                        j=np.searchsorted(a[:,0],peaks,side='right')-1
                        b=a[j.clip(0)] if len(a) else np.zeros((200,8))
                        delta=peaks-b[:,0]
                        m=b[(j>=0)&(delta<=12)&(delta<np.rint(b[:,4]*5/65536))]
                        err=m[:,[1,3,4]]/65536/[v,2*v,4]-1
                        yield [dist,n,g,'RBC' if kind==1 else 'PLT',seed,t,f,int(bool(f&65536)),len(m),sum(m[:,6]==kind),
                               len(a)-len(m),len(blank),bt,bf,*np.bincount(a[:,6],minlength=7),
                               *np.bincount(m[:,6],minlength=7),*err.sum(0),*abs(err).sum(0)]
if __name__=='__main__':
    labels='unknown RBC PLT pair axis giant fragment'.split()
    with tempfile.TemporaryDirectory() as tmp,open(sys.argv[1],'w',newline='') as out:
        w=csv.writer(out)
        w.writerow('noise level gain truth seed trailer flags high matched correct extra blank blankTrailer blankFlags'.split()+labels+
                   ['matched_'+k for k in labels]+'sumH sumA sumW absH absA absW'.split())
        w.writerows(matrix(Path(tmp)))
