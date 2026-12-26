"""DMA-3K. Run at integration root. Reads committed snapshots, builds in TEMP only.
One unchanged DMA-3J oracle. Compare host and Windows replay, then profile host.
Independent DMA pacing, target clocks, stack safety and WCET are outside scope.
"""
import io, os, random, runpy, shutil, statistics, subprocess as sp, sys, tempfile, zipfile
from pathlib import Path

BASE='d8ed62c'
OLD='6adc5fd33e7fcc497202b3ad1e3391cb1063fa44'
FAST='cb05bea'
FILES=['firmware/adaptive_dsp.c','firmware/calibration.c']
MODULES=['firmware/'+x+'.c' for x in
         'adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()]
DEFS='-O2 -std=c11 -Ifirmware -DHP_ADAPTIVE_REPLAY -DDSP_EXPERIMENT -DAUTO_SYNC -DSHARED_GUARD -DOVERLAP -DWAVE_SLOTS=3'.split()

PROFILE=r"""
#define main replay_entry
#include "firmware/main.c"
#undef main
#ifdef _WIN32
#include <windows.h>
static long long now(void){LARGE_INTEGER t;QueryPerformanceCounter(&t);return t.QuadPart;}
static long long hz(void){LARGE_INTEGER t;QueryPerformanceFrequency(&t);return t.QuadPart;}
#else
#include <time.h>
static long long now(void){struct timespec t;timespec_get(&t,TIME_UTC);return t.tv_sec*1000000000LL+t.tv_nsec;}
static long long hz(void){return 1000000000LL;}
#endif
/* Time only full halves. Classification still runs to release waveform slots.
   Exclude file I/O and UART and discard TX only in this private timer. */
int main(int argc,char **argv){
 if(argc!=2 || !freopen(argv[1],"rb",stdin))return 2;
 long long cap=0,cls=0,worst=0;
 unsigned n=0;
 for(;;){
   Sample *buf=dma_begin(produced);
   if(!buf)return 3;
   size_t k=fread(buf,sizeof *buf,HALF,stdin);
   if(ferror(stdin)||!dma_complete(produced,k))return 4;
   if(!k)break;
   long long t=now();
   if(!dma_consume(consumed))return 5;
   long long u=now();
   Classify_Task(NULL);
   long long v=now();
   if(k==HALF){
     cap+=u-t;cls+=v-u;n++;
     if(u-t>worst)worst=u-t;
   }
   get=put;
 }
 if(!n || fault || stats.flags || lost || txlost || overlap_skipped() || active)return 6;
 double us=1000000.0/hz();
 printf("%u %u %.6f %.6f %.6f\n",stats.total,n,cap*us/n,cls*us/n,worst*us);
 return 0;
}
"""

def check(condition,msg):
    if not condition:raise RuntimeError(msg)

def git(*args):
    return sp.check_output(['git',*args])

def prepare(tmp):
    for rev in (BASE,FAST):
        print(rev,git('rev-parse','--verify',rev+'^{commit}').decode().strip(),flush=True)
    check(git('rev-parse',FAST+'^').decode().strip()==OLD,'Unexpected DSP parent')
    check(set(git('diff','--name-only',OLD,FAST,'--','firmware').decode().splitlines())==set(FILES),'Review changed DSP paths')
    for f in FILES:
        check(git('show',BASE+':'+f)==git('show',OLD+':'+f),'Unexpected integrated source '+f)
    with zipfile.ZipFile(io.BytesIO(git('archive','--format=zip',BASE,'firmware','vendor','build.py','tests/dma3j.py','tests/dsp_replay.c'))) as z:
        z.extractall(tmp)
    (tmp/'tests/fast_math.c').write_bytes(git('show',FAST+':tests/fast_math.c'))
    return {f:git('show',FAST+':'+f) for f in FILES}

def build(tmp,label):
    opt=['-DDSP_FAST'] if label=='fast' else []
    def call(*args):sp.run(args,cwd=tmp,check=True)
    if os.name=='nt':
        call(sys.executable,'-B','build.py','--adaptive-replay')
        for mode in ('host','rtos'):
            (tmp/f'build/hp_adaptive_{mode}.exe').replace(tmp/f'{label}_{mode}.exe')
    else:
        call('gcc',*DEFS,*opt,'firmware/main.c',*MODULES,'-o',label+'_host.exe')
    call('gcc',*DEFS,*opt,'timer.c',*MODULES,'-o',label+'_timer.exe')
    if label=='fast':
        call('gcc',*DEFS,*opt,'tests/fast_math.c','firmware/calibration.c','-o','math.exe')
        call(str(tmp/'math.exe'))
    if all(shutil.which('arm-none-eabi-'+x) for x in ('gcc','nm','size')):
        for cpu in ('cortex-m4','cortex-m7'):
            print(label,cpu,'object inspection only',flush=True)
            for f in FILES:
                obj=Path(f).stem+'.o'
                call('arm-none-eabi-gcc','-mthumb','-mcpu='+cpu,'-mfloat-abi=soft',*DEFS,*opt,'-c',f,'-o',obj)
                call('arm-none-eabi-size',obj)
                refs=sp.check_output(['arm-none-eabi-nm','-u',obj],cwd=tmp,text=True)
                print('division references:',[x.split()[-1] for x in refs.splitlines() if 'div' in x],flush=True)
    else:print('ARM tools unavailable, skipped object inspection')

def main(tmp):
    new=prepare(tmp)
    funcs=runpy.run_path(str(tmp/'tests/dma3j.py'))
    modes=['host','rtos'] if os.name=='nt' else ['host']
    print('Modes:',modes,flush=True)
    (tmp/'timer.c').write_text(PROFILE)
    sp.run(['gcc',*DEFS[0:3],*DEFS[4:],'tests/dsp_replay.c',*MODULES,'-o','oracle.exe'],cwd=tmp,check=True)
    build(tmp,'base')
    for name,data in new.items():(tmp/name).write_bytes(data)
    path=tmp/'build.py'
    src=path.read_text()
    marker="opts=['-DHP_ADAPTIVE_REPLAY'"
    check(src.count(marker)==1,'Review build.py flags')
    path.write_text(src.replace(marker,"opts=['-DDSP_FAST','-DHP_ADAPTIVE_REPLAY'"))
    build(tmp,'fast')
    inp=tmp/'input.bin'
    def launch(stem):
        return sp.run([tmp/(stem+'.exe'),inp],capture_output=True,timeout=240)
    tested=0
    for name,data,n,bits in funcs['cases'](True):
        inp.write_bytes(data)
        oracle=None
        if not bits:
            p=launch('oracle')
            check(p.returncode==0,name+' oracle failed')
            oracle=funcs['normalized'](funcs['frames'](p))
        first=None
        for label in ['base','fast']:
            for mode in modes:
                arm=label+'_'+mode
                p=launch(arm)
                msg=f'{name} {arm} rc={p.returncode} stderr={p.stderr[-180:]!r}'
                check(p.returncode==int(bool(bits)),msg)
                rows=funcs['frames'](p)
                check(len(rows)>n and all(k=='E' for k,v in rows[:n]) and all(k!='E' for k,v in rows[n:]),msg)
                key,v=rows[n]
                check(v[1]<=128 and v[2]==0 and p.stderr.decode().strip()==f'ADAPT skip=0 cap=0 tx=0 total={n} peak={v[1]}',msg)
                if bits:check(key=='F' and len(rows)==n+1 and v[0]==bits,msg)
                else:check(key=='S' and funcs['normalized'](rows)==oracle,msg)
                result=(p.stdout,p.stderr,p.returncode)
                if first is None:first=result
                check(first==result,msg+' UART or diagnostics differ from base host')
                tested+=1
        if name.startswith(('step','long','dead','exact','double','fifo')):print(name,n,'matched',flush=True)
    print(tested,'executions agreed across all 51 fixtures',flush=True)
    print('Host microseconds per full half. Median of 5 run means. Max is observed capture only.')
    for n,gap in [(10000,500),(2000,250)]:
        inp.write_bytes(funcs['stream'](n,gap,30,False)[:4*n*gap])
        samples={'base':[],'fast':[]}
        for i in range(6):
            for label in (['fast','base'] if i%2 else ['base','fast']):
                p=launch(label+'_timer')
                check(p.returncode==0,f'{label} timer failed {p.returncode}')
                a,b,c,d,e=p.stdout.split()
                check((int(a),int(b))==(n,n*gap//256),'timer counts')
                if i:samples[label].append(tuple(map(float,(c,d,e))))
        med={}
        for label,values in samples.items():
            cap,cls,peak=zip(*values)
            med[label]=statistics.median(cap)
            print(n,label,'capture+sync',med[label],'classifier task',statistics.median(cls),'max',max(peak))
        print('Capture time reduction %.2f%%'%(100*(1-med['fast']/med['base'])))
    print('No independent DMA, target cycles, CPU load or deadline claim.')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='hp_3k_') as temp:main(Path(temp).resolve())
