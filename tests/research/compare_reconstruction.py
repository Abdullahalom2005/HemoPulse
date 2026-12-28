"""Compare complete UART and SQI output against a saved pre-change host build."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tempfile import TemporaryDirectory
import subprocess
from verify_reconstruction import ROOT, CASES, SEEDS, generate, mismatch, atypical, stream

def inputs():
    for seed in SEEDS:
        for case in CASES:
            yield case,seed,generate(case,seed)[0]
        for case in ('variant_hidden','variant_single','variant_holdout','variant_holdout_single'):
            yield case,seed,mismatch(case,seed)[0]
    yield 'atypical',0,atypical('unseen_single')[0]
    for case in ('fixed','drifting','shared','severe','severe_blank'):
        yield case,7331,stream(case,7331)[0]

def compare(previous,current):
    count=events=0
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'adc.bin'
        for case,seed,data in inputs():
            path.write_bytes(data)
            a,b=[subprocess.run([exe,path],capture_output=True,check=True,timeout=45)
                 for exe in (previous,current)]
            if (a.stdout,a.stderr)!=(b.stdout,b.stderr):
                raise AssertionError((case,seed))
            count+=1
            events+=len(a.stderr.splitlines())
    print(count,'streams,',events,'events, identical UART and diagnostic bytes')

if __name__=='__main__':
    compare(Path(sys.argv[1]).resolve(),ROOT/'build/reconstruct.exe')
