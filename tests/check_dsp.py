"""Independent replay checks on additional seeds and Member 4's generator."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from dsp_challenge import ROOT, synth, run, decode, PAIR
from generate import generate


def check():
    target = ROOT/'build/adaptive.exe'
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        old = Path.cwd()
        try:
            os.chdir(tmp)
            verify_in_temp(target)
        finally:
            os.chdir(old)


def verify_in_temp(target):
    Path('build').mkdir()
    path = Path('build/input.bin')
    # Shift the entire optical stream, including noise. Keep truth on the
    # impedance timebase and report sensitivity without hiding weak cases.
    data,truth = synth('combined',2300)
    pairs = list(PAIR.iter_unpack(data))
    for delay in (0,2,5,10):
        shifted = b''.join(PAIR.pack(z,pairs[i-delay][1] if i>=delay else 512)
                           for i,(z,_) in enumerate(pairs))
        row = run('combined',2300,'calibrated',shifted,truth,path)
        aligned = run('combined',2300,'calibrated',shifted,truth,path,lag=delay)
        print('delay',delay,'correct PLT',row['correct_plt'],'of',row['true_plt'],
              'missed events',row['missed'],'after alignment',aligned['correct_plt'])
        assert aligned['correct_plt']==80 and not aligned['missed']
    for case in ('combined','blank'):
        rows = []
        for seed in range(2300,2310):
            data,truth = synth(case,seed)
            rows.append(run(case,seed,'calibrated',data,truth,path))
        assert all(r['valid'] for r in rows)
        assert all(r['lost']==0 and r['extra_counts']==0 for r in rows)
        assert all(r['correct_plt']==r['true_plt'] for r in rows)
        print(case, {k:sum(r[k] for r in rows) for k in
                     ('correct_plt','true_plt','missed','extra_triggers','extra_counts','lost')})
    for case in ('normal','mixed','clog','compound','burst','fault'):
        truth = generate(case,2,44,16)
        proc = subprocess.run([target,path],capture_output=True)
        rows = decode(proc.stdout)
        summary = next(r for r in rows if r[0] in ('S','F'))
        if case=='fault':
            assert proc.returncode==1 and summary[0]=='F' and summary[1]&2
            assert not any(r[0] in ('S','H','P') for r in rows)
            continue
        assert proc.returncode==0 and summary[0]=='S' and summary[3]==0
        events = [r for r in rows if r[0]=='E']
        assert len(events)==len(truth)
        assert all(abs(e[1]-t[0])<=16 for e,t in zip(events,truth))
        correct = sum(e[2]==t[1] for e,t in zip(events,truth))
        assert correct==len(events)
        if case in ('clog','compound'):
            assert summary[1] & 48 == (16 if case=='clog' else 48)
        print(case,correct,len(events),'flags',summary[1])
    for bad in ('0 1 2 3 4 5','80 0 1 2 3 4','80 1 2 3 4 5','80 1200'):
        Path('bad.ref').write_text(bad)
        assert subprocess.run([target,path,'bad.ref'],capture_output=True).returncode==2
    for pair,mask in [((0,512),1),((512,4095),2),((65535,512),1)]:
        path.write_bytes(PAIR.pack(*pair))
        # Values above 12 bits are malformed input: main.c also sets INPUT_ERROR (16384).
        bad = max(pair)>4095
        proc = subprocess.run([target,path],capture_output=True)
        assert proc.returncode==int(bad), (pair,proc.returncode)
        assert decode(proc.stdout)[0][:2]==['F',mask|(16384 if bad else 0)]


if __name__=='__main__':
    check()
