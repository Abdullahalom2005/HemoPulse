"""DMA-3L. Run from the integration repository. Only temporary trees are built.
Compare the four firmware changes at 6114f91 with DSP_FAST off and on.
Windows runs host and FreeRTOS. Other platforms run the host only.
"""
import argparse, io, os, re, runpy, shutil, struct, subprocess as sp, sys, tempfile, zipfile
from pathlib import Path

BASE = 'd8ed62cf5eaaaaa6c4ad42f2eab8527253e9a7a5'
OLD = '6adc5fd33e7fcc497202b3ad1e3391cb1063fa44'
FAST = 'cb05beaeaff1c585f554e7427d8c99e8392f3d29'
FILES = ['firmware/'+name+'.c' for name in ('adaptive_dsp','anomaly','calibration','statistics')]
MODES = ('host','rtos') if os.name=='nt' else ('host',)

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def git(*args):
    return sp.check_output(['git',*args])

def prepare(root):
    rev = git('rev-parse','--verify','6114f91^{commit}').decode().strip()
    print('Integration',BASE,'DSP',rev,flush=True)
    check(git('rev-parse',rev+'^').decode().strip()==FAST,'Unexpected DSP parent')
    changes = git('diff','--name-only',OLD,rev,'--','firmware').decode().splitlines()
    check(set(changes)==set(FILES),changes)
    with zipfile.ZipFile(io.BytesIO(git('archive','--format=zip',BASE,'firmware','vendor',
                                        'build.py','tests/dma3j.py','tests/dsp_replay.c'))) as z:
        z.extractall(root)
    for f in FILES:
        check(git('show',BASE+':'+f)==git('show',OLD+':'+f),'Base changed '+f)
        (root/f).write_bytes(git('show',rev+':'+f))

def gates(root, api):
    q=struct.pack('<HH',512,512)
    h=struct.pack('<HH',1952,1448)
    normal=h*20+q*480
    path=root/'gate.bin'
    result=[]
    # Width, extra gap, falling edge present, integrated terminal flags.
    for w,g,tail,bits in [(92,0,1,0),(93,0,1,8192),(93,1000,1,8208),
                          (100,1000,1,8208),(156,0,1,8192),(157,0,1,40960),
                          (180,0,1,40960),(100,0,0,16384),(180,0,0,57344)]:
        path.write_bytes(q*100+normal*70+q*g+h*w+(q*500+normal*3 if tail else b''))
        fault=bool(bits & (32768|16384))
        n=74 if tail else 70
        first=None
        for mode in MODES:
            exe=root/'build'/('hp_adaptive_'+mode+'.exe')
            p=sp.run([exe,path],cwd=root,capture_output=True,timeout=60)
            rows=api['frames'](p)
            info=(mode,w,g,tail,p.returncode,p.stderr[-180:],rows[69:76])
            check(len(rows)>n and all(k=='E' for k,v in rows[:n]),info)
            key,s=rows[n]
            check(key==('F' if fault else 'S') and s[0]==bits and s[2]==0,info)
            check(p.returncode==int(fault) and 0<s[1]<=128,info)
            check(p.stderr.decode().strip()==f'ADAPT skip=0 cap=0 tx=0 total={n} peak={s[1]}',info)
            if fault:
                check(len(rows)==n+1,info)
            else:
                check(s[5]==73 and all(v[1]==1 for k,v in rows[71:n]),info)
                check(sum(v[2] for k,v in rows if k=='H' and v[0]==0)==73,info)
                check(all(k in ('P','H') for k,v in rows[n+1:]),info)
                e=rows[70][1]
                check(e[1]==3 if w==92 else e[1:3]==(0,0) and s[4]==0,info)
            payload=(p.returncode,p.stdout,p.stderr)
            check(first is None or first==payload,info)
            first=payload
        result.append(first)
        print('width',w,'gap',g,'released',tail,'events',n,key,bits,'PASS',flush=True)
    return result

def arm(root, fast):
    prefix='arm-none-eabi-'
    if not all(shutil.which(prefix+x) for x in ('gcc','objdump','size')):
        print('ARM inspection SKIPPED')
        return
    for cpu in ('cortex-m4','cortex-m7'):
        opts=['-O2','-std=c11','-Ifirmware','-mthumb','-mcpu='+cpu,'-mfloat-abi=soft',
              '-DDSP_EXPERIMENT','-DAUTO_SYNC','-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
        if fast:
            opts.append('-DDSP_FAST')
        objects=[]
        for f in FILES:
            obj=Path(f).stem+'.o'
            sp.run([prefix+'gcc',*opts,'-c',f,'-o',obj],cwd=root,check=True)
            objects.append(obj)
        print(cpu,'four objects only',flush=True)
        sp.run([prefix+'size',*objects],cwd=root,check=True)
        dis=sp.check_output([prefix+'objdump','-dr','calibration.o'],cwd=root,text=True)
        fn=None
        calls=[]
        for line in dis.splitlines():
            m=re.match(r'^\s*[0-9a-fA-F]+ <([^>]+)>:',line)
            if m:
                fn=m[1]
            ref=re.search(r'R_ARM_\w+\s+(__aeabi_u?ldivmod)\b',line)
            if ref:
                calls.append((fn,ref[1]))
        print('calibration 64-bit division relocations',calls,flush=True)
        check(calls and all(fn for fn,_ in calls),'Review disassembly format')
        if fast:
            check(all(fn=='calibrate' for fn,_ in calls),'Unexpected division caller')

def verify(root,trials):
    build=root/'build.py'
    src=build.read_text()
    marker="opts=['-DHP_ADAPTIVE_REPLAY'"
    check(src.count(marker)==1,'Review adaptive flags')
    api=runpy.run_path(str(root/'tests/dma3j.py'))
    print('Modes',MODES,flush=True)
    for fast in (False,True):
        print('6114f91 DSP_FAST',fast,flush=True)
        if fast:
            build.write_text(src.replace(marker,"opts=['-DDSP_FAST','-DHP_ADAPTIVE_REPLAY'"))
        if 'rtos' in MODES:
            sp.run([sys.executable,'-B','build.py','--adaptive-replay'],cwd=root,check=True)
        else:
            host=src if not fast else build.read_text()
            stop=host.index("    run('gcc',*flags,*opts,'-DRTOS'")
            sp.run([sys.executable,'-B','-c',host[:stop],'--adaptive-replay'],cwd=root,check=True)
        test=(root/'tests/dma3j.py').read_text()
        if 'rtos' not in MODES:
            check(test.count("for mode in ('host','rtos'):")==1,'Review host test loop')
            test=test.replace("for mode in ('host','rtos'):","for mode in ('host',):")
        (root/'check.py').write_text(test)
        sp.run([sys.executable,'-B','check.py','--long','--trials',str(trials)],cwd=root,check=True)
        observed=gates(root,api)
        if fast:
            check(observed==standard,'Gate results differ between fast and standard')
        else:
            standard=observed
        arm(root,fast)
    print('DMA-3L PASS',MODES,'replay only. No independent DMA or cycle claim.')

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--trials',type=int,default=1)
    args=ap.parse_args()
    if args.trials<1:
        ap.error('trials must be positive')
    with tempfile.TemporaryDirectory(prefix='hp_3l_') as folder:
        root=Path(folder).resolve()
        prepare(root)
        verify(root,args.trials)
