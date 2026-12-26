import binascii,subprocess,time,sys,csv,statistics
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'simulation'))
from generate import generate
def run(name,expected_exit=0):
    before=time.perf_counter()
    p=subprocess.run(['build/'+name+'.exe','build/input.bin'],capture_output=True,timeout=35,check=False)
    if p.returncode!=expected_exit:
        raise RuntimeError(f"{name} exit {p.returncode}, expected {expected_exit}, tail={p.stdout[-120:]!r}")
    ms=(time.perf_counter()-before)*1000
    Path('build/'+name+'.uart').write_bytes(p.stdout)
    rows=[]
    for line in p.stdout.splitlines():
        raw,crc=line.split(b'*')
        assert binascii.crc_hqx(raw,65535)==int(crc,16)
        seq,key,*nums=raw.decode().split(',')
        assert int(seq)==len(rows)
        rows.append([key,*map(int,nums)])
    return rows,ms

def test(case,noise,seed,gain):
    truth=generate(case,noise,seed,gain)
    rc=int(case=='fault')
    rows,ms=run('host',rc)
    other,_=run('model',rc)
    real,_=run('rtos',rc)
    # Queue depth depends on OS scheduling.
    def normalize(r):return [x[:2]+x[3:] if x[0] in ('S','F') else x for x in r]
    assert normalize(rows)==normalize(other)==normalize(real)
    s=next(x for x in real if x[0] in ('F','S'))
    assert s[3]==0
    print(case,noise,s,flush=True)
    if case=='fault':
        for frames in (rows,other,real):
            assert frames==[['F',16384|2,0,0]], frames[-2:]
        return [case,noise,len(truth),'suppressed','','',s[1],s[2],round(ms,2)]
    assert s[0]=='S'
    expected={'micro':64,'macro':128,'wide':256,'clog':16,'compound':48,'drift':4}.get(case,0)
    assert s[1]&expected==expected
    events=[x for x in rows if x[0]=='E']
    assert len(events)==len(truth)
    from reference import reference
    ref=list(reference(Path("build/input.bin").read_bytes()))
    assert len(ref)==len(events)
    delta=[max(abs(a-b/65536) for a,b in zip(r[1:],e[4:])) for r,e in zip(ref,events)]
    disagreement=sum(r[0]!=e[2] for r,e in zip(ref,events))
    if case=="clog":assert not s[1]&32
    correct=base=0
    errors=[]
    for (_,t,k,c,h,scatter,area,width,rise),(start,label,volume) in zip(events,truth):
        assert abs(t-start)<10
        correct+=k==label
        base+=(2 if h<30*65536 else 1)==label
        errors.append(abs(h/65536-volume))
    for channel in range(2):
        assert sum(x[3] for x in rows if x[:2]==['H',channel])==s[6+channel]
    return [case,noise,len(events),round(100*correct/len(events),2),round(100*base/len(events),2),round(statistics.mean(errors),3),s[1],s[2],round(ms,2),disagreement,round(max(delta),6)]
if __name__=='__main__':
    if len(sys.argv)>1:
        a=sys.argv[1:]
        print(test(a[0],int(a[1]),int(a[2]),float(a[3])))
    else:
        with open('results/results.csv','w',newline='') as f:
            w=csv.writer(f)
            w.writerow('case noise events accuracy_pct baseline_pct height_MAE_fL flags peak host_ms float_disagreements max_feature_delta'.split())
            for case in 'normal mixed micro macro wide low clog compound drift fault steady burst'.split():
                for noise in ([2] if case in ('steady','burst','fault') else [1,2,3]):
                    w.writerow(test(case,noise,42+noise,16))
