"""Fit a two-threshold scatter/height rule for synthetic overlap events."""
from generate import generate
from reference import reference
from pathlib import Path
import json

def samples(seed):
    labels=generate('mixed',3,seed,16)
    ref=list(reference(Path('build/input.bin').read_bytes()))
    assert len(labels)==len(ref)
    return [(s/h,k) for (_,k,_),(_,h,s,*_) in zip(labels,ref) if k in (0,5,6)]

def score(data,lo,hi):
    return sum((6 if x<lo else 5 if x>hi else 0)==k for x,k in data)/len(data)

if __name__=='__main__':
    train=samples(805)
    valid=samples(901)
    # Choose the midpoint of the gap between adjacent training classes.
    def boundary(left,right):
        return round((max(x for x,k in train if k==left)+min(x for x,k in train if k==right))*32768)
    low,high=boundary(6,0),boundary(0,5)
    result=dict(fragment_below_q16=low,giant_above_q16=high,
                validation_accuracy=score(valid,low/65536,high/65536),validation_size=len(valid))
    Path('results/thresholds.json').write_text(json.dumps(result,indent=2))
    print(result)
