"""DMA-3R. Temporary FAST replay experiment. Run at integration root.
Compare the existing loop against 32-pair chunks. No source file is edited.
Requires tests/dma3o.py and tests/dma3j.py. No RTOS or hardware timing model.
"""
import runpy, struct, subprocess as sp, shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import dma3o as o

OLD=""" unsigned used=0;
 while(used<h->count){
   Sample x=buf[used];
   if(x.z>4095 || x.s>4095){
     if(x.z>4095)fault|=ZFAIL;
     if(x.s>4095)fault|=SFAIL;
     fault|=INPUT_ERROR;
     break;
   }
   capture(x);
   if(++used%32==0)service_sync(buf+used-32,32);
 }
 if(used%32)service_sync(buf+used-used%32,used%32);
"""
NEW=""" const Sample *end=buf+h->count;
 while(buf<end){
   unsigned left=(unsigned)(end-buf);
   const Sample *limit=left<32 ? end : buf+32;
   const Sample *cur=buf;
   do{
     Sample x=*cur;
     if((x.z|x.s)>4095){
       if(x.z>4095)fault|=ZFAIL;
       if(x.s>4095)fault|=SFAIL;
       fault|=INPUT_ERROR;
       break;
     }
     capture(x);
   }while(++cur!=limit);
   if(cur!=buf)service_sync(buf,(unsigned)(cur-buf));
   if(cur!=limit)break;
   buf=limit;
 }
"""

def stage(root,label):
    tmp=root/label
    tmp.mkdir()
    fw=tmp/'firmware'
    fw.mkdir()
    for name in o.UNITS+['main']:
        shutil.copyfile(Path('firmware')/(name+'.c'),fw/(name+'.c'))
    for path in Path('firmware').glob('*.h'):
        shutil.copyfile(path,fw/path.name)
    path=fw/'main.c'
    src=path.read_text()
    o.require(src.count(OLD)==1,'Unexpected dma_consume source. Review before proceeding.')
    path.write_text(src.replace(OLD,NEW) if label=='chunk' else src)
    opts=['-O2','-std=c11','-ffunction-sections','-fdata-sections','-I'+str(fw),
          '-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC','-DSHARED_GUARD',
          '-DOVERLAP','-DWAVE_SLOTS=3','-DDSP_FAST']
    units=[str(fw/(s+'.c')) for s in o.UNITS]
    sp.run(['gcc',*opts,'firmware/main.c',*units,'-o','host.exe'],cwd=tmp,check=True)
    (tmp/'profile.c').write_text(o.C)
    (tmp/'link.ld').write_text(o.LD)
    flags=opts+['profile.c']+units
    sp.run(['gcc',*flags,'-o','native.exe'],cwd=tmp,check=True)
    return tmp,flags

def inputs(api):
    yield from api['cases'](True)
    q=struct.pack('<HH',512,512)
    for n in (1,30,31,32,33,63,64,65,255,256,257,287,288,289):
        yield 'tail-'+str(n),q*n,0,0
        for mask in (1,2,3):
            bad=struct.pack('<HH',4096 if mask&1 else 512,65535 if mask&2 else 512)
            yield f'bad-at-{n}-{mask}',q*n+bad+q*300,0,16384|mask

def test(root):
    api=runpy.run_path('tests/dma3j.py')
    builds=[stage(root,x) for x in ('base','chunk')]
    path=root/'sample.bin'
    for index,(name,data,n,bits) in enumerate(inputs(api),1):
        path.write_bytes(data)
        results=[]
        for tmp,_ in builds:
            proc=sp.run([tmp/'host.exe',path],cwd=tmp,timeout=120,capture_output=True)
            rows=api['frames'](proc)
            o.require(proc.returncode==int(bool(bits)) and len(rows)>n and
                      all(k=='E' for k,v in rows[:n]) and rows[n][0]==('F' if bits else 'S')
                      and rows[n][1][2]==0 and (not bits or rows[n][1][0]==bits),
                      (name,tmp.name,proc.returncode,rows[-3:]))
            results.append((proc.stdout,proc.stderr,proc.returncode))
        o.require(results[0]==results[1],name+' replay mismatch')
    print(index,'native host comparisons passed. UART, diagnostics and exits identical.',flush=True)
    cases=list(o.fixtures())
    for name,data,n in cases:
        for tmp,_ in builds:
            (tmp/'in.bin').write_bytes(data)
            sp.run([tmp/'native.exe'],cwd=tmp,check=True,timeout=15)
        ref=(builds[0][0]/'out.bin').read_bytes()
        o.require(len(ref)==256+n*32 and ref==(builds[1][0]/'out.bin').read_bytes(),name)
        (root/(name+'.bin')).write_bytes(ref)
    for cpu in ('cortex-m4','cortex-m7'):
        for tmp,flags in builds:o.build_arm(tmp,flags,cpu)
        print(cpu,'capture instruction hooks per pair, sync included')
        print('case          base    chunk    saved   change    max/half base -> chunk')
        for name,data,n in cases:
            costs=[]
            for tmp,_ in builds:
                raw,perhalf,total=o.run_arm(tmp,cpu,data)
                o.require(total==n and raw==(root/(name+'.bin')).read_bytes(),(cpu,name,tmp.name))
                cap=[v[0] for v in perhalf]
                costs.append((sum(cap)*4/len(data),max(cap)))
            (a,ma),(b,mb)=costs
            print(f'{name:10} {a:7.2f} {b:8.2f} {a-b:8.2f} {(b/a-1)*100:+7.2f}% {ma:9} -> {mb}',flush=True)
    print('DMA-3R equivalence PASS. Negative change means fewer hooks. No cycle or timing claim.')

if __name__=='__main__':
    print(sp.check_output(['arm-none-eabi-gcc','--version'],text=True).splitlines()[0])
    with TemporaryDirectory(prefix='hp3r_') as d:test(Path(d).resolve())
