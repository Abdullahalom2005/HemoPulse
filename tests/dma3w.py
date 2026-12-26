"""DMA-3W. Paired native scheduling experiment on the DMA-3V harness.
Run from repository root. Needs dma3j.py, dma3t.py and dma3v.py in tests.
Both modes drain TX. Deferred copies into a test-only 128-event spool, then
emits after producer join. No extra thread, no hardware or RTOS timing claim.
Collisions exit 1 after reporting. Other check failures raise exceptions.
"""
import argparse, os, re, csv, runpy, subprocess as sp
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile
import dma3v as v
from dma3t import check

def build(tmp,period):
    fw=Path('firmware').resolve()
    src=v.instrument(tmp,period)
    src=v.edit(src,'REQUIRE(argc==6);','REQUIRE(argc==7); defer_events=atoi(argv[6]);')
    path=tmp/'traced_main.c'
    s=path.read_text()
    point='static void Telemetry_Task(void *arg){'
    s=v.edit(s,point,'''static Event spool[128];
static unsigned saved;
static int defer_events;
static void deliver(Event e){
    if(!defer_events){emit(e);return;}
    REQUIRE(saved<128);
    spool[saved++]=e;
}
'''+point)
    s=v.edit(s,'emit(tx[get%HP_CAPACITY]);','deliver(tx[get%HP_CAPACITY]);')
    mark='if(finished && get==READ(put)){'
    s=v.edit(s,mark,mark+'''
     if(defer_events){
         for(unsigned i=0;i<saved;i++)emit(spool[i]);
     }''')
    path.write_text(s)
    (tmp/'probe.c').write_text(src)
    units='adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'
    flags=['gcc','-O2','-std=c11','-I'+str(fw),'-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT',
           '-DAUTO_SYNC','-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3','-DDSP_FAST']
    if os.name!='nt':flags.append('-pthread')
    for name,source in [('base',fw/'main.c'),('probe','probe.c')]:
        sp.run([*flags,source,*[fw/(x+'.c') for x in units.split()],'-o',name+'.exe'],cwd=tmp,check=True)

def experiment(tmp,args,output):
    period=round(args.period_us*10)
    build(tmp,period)
    api=runpy.run_path('tests/dma3j.py')
    stream=api['stream']
    path=tmp/'stream.bin'
    cases=[('fifo49',next(api['cases'](False))[1]),('10k',stream(32,500,30,False)[:64000]),
           ('20k',stream(64,250,30,False)[:64000]),('doublets',stream(64,250,30,True)[:64000]),
           ('tail',stream(49,250,30,False))]
    def launch(data,defer,mode=0,target=0):
        return sp.run([tmp/'probe.exe',path,str(len(data)//4),'1',str(mode),str(target),str(defer)],
                      cwd=tmp,timeout=15,capture_output=True)
    data=cases[0][1]
    path.write_bytes(data)
    for defer in (0,1):
        for mode in (1,2):
            for k in (0,1):
                p=launch(data,defer,mode,k)
                check(p.returncode==8 and p.stderr.decode().strip()==
                      f'OVR attempted={k+2} consumed={k+(mode==2)} mode={mode}',p.stderr)
                check(all(tag=='E' for tag,_ in api['frames'](sp.CompletedProcess([],0,p.stdout,b''))),'unexpected summary')
    print('8 forced checks passed. Full half period',period/10,'us. Trace times in 0.1 us.')
    fields='case trial order mode period_us rc state victim before after nextBefore nextAfter refuse late prevFree prevDSPend prevUARTend readStart free compressed uart_overlap'.split()
    writer=csv.DictWriter(output,fieldnames=fields)
    writer.writeheader()
    stats=[Counter(),Counter()]
    pairs=Counter()
    for case_idx,(name,data) in enumerate(cases):
        path.write_bytes(data)
        ref=sp.run([tmp/'base.exe',path],cwd=tmp,capture_output=True,check=True,timeout=10)
        rows=api['frames'](ref)
        check(any(k=='S' and a[2]==0 for k,a in rows) and b'skip=0 cap=0 tx=0 ' in ref.stderr,name)
        check(sum(k=='E' for k,a in rows)<=128,'spool too small')
        misses=[0,0]
        for i in range(args.trials):
            failed=[False,False]
            for order,defer in enumerate((0,1) if (i+case_idx)%2==0 else (1,0)):
                p=launch(data,defer)
                label=('inline','deferred')[defer]
                row=dict(case=name,trial=i+1,order=order+1,mode=label,period_us=args.period_us,rc=p.returncode)
                h=stats[defer]
                if p.returncode==8:
                    text=p.stderr.decode()
                    check('mode=0' in text and ref.stdout.startswith(p.stdout),text)
                    check(all(tag=='E' for tag,_ in api['frames'](sp.CompletedProcess([],0,p.stdout,b''))),text)
                    values=dict(re.findall(r'(\w+)=([^\s]+)',text))
                    check(values.get('state') in ('READY','READING'),text)
                    row.update({k:values[k] for k in fields[6:-2]})
                    # Descriptive signals may overlap. Timings alone cannot establish a cause.
                    row['compressed']=int(int(row['nextBefore'])*2<period)
                    row['uart_overlap']=int(int(row['prevDSPend'])!=-99999999 and
                                             int(row['prevDSPend'])<=int(row['refuse'])<int(row['prevUARTend']))
                    for k in ('compressed','uart_overlap'):h[k]+=row[k]
                    h[row['state']]+=1
                    misses[defer]+=1
                    failed[defer]=True
                else:
                    check((p.returncode,p.stdout,p.stderr)==(0,ref.stdout,ref.stderr),(row,p.stderr))
                    h['pass']+=1
                writer.writerow(row)
            pairs[tuple(failed)]+=1
        output.flush()
        print(name,'collisions inline',misses[0],'deferred',misses[1],'out of',args.trials,flush=True)
    for label,h in zip(('inline','deferred'),stats):
        print(label,' '.join(f'{key}={h[key]}' for key in ('pass','READY','READING','compressed','uart_overlap')))
    print('Paired outcomes: both pass',pairs[False,False],'inline only failed',pairs[True,False],
          'deferred only failed',pairs[False,True],'both failed',pairs[True,True])
    print('compressed = publication samples less than half a period apart.')
    print('uart_overlap = refusal timestamp within previous telemetry interval. Signals can overlap.')
    print(sum(h['pass'] for h in stats),'completed trials matched host output. No hardware timing claim.')
    return int(any(h['READY']+h['READING'] for h in stats))

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--period-us',type=float,default=51.2)
    ap.add_argument('--trials',type=int,default=10)
    args=ap.parse_args()
    if not (1<=args.period_us<=10000 and 1<=args.trials<=100 and
            abs(args.period_us*10-round(args.period_us*10))<1e-6):ap.error('invalid period or trials')
    Path('build').mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='hp3w_') as d, NamedTemporaryFile(mode='w',newline='',delete=False,
            dir='build',prefix='dma3w_',suffix='.csv') as file:
        print('CSV',file.name)
        raise SystemExit(experiment(Path(d).resolve(),args,file))
