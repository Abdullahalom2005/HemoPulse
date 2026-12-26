"""Member 2: replay hostile synthetic inputs through the C host detector.

Run after python tests/build_dsp.py. Results and temporary streams stay under build/.
The causal median is an experiment, not part of the shipped firmware.
"""
import csv
import math
import random
import struct
import subprocess
import sys
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dashboard'))
sys.path.insert(0, str(ROOT / 'simulation'))
from uart_decoder import decode
from reference import reference

PAIR = struct.Struct('<HH')
# Gaussian sigma, gain, sinusoidal drift amplitude, spike probability, events
CASES = {
    'clean': (0, 16, 0, 0, True),
    'spikes': (2, 16, 0, .003, True),
    'noise': (6, 16, 0, 0, True),
    'combined': (6, 12, 45, .003, True),
    'blank': (6, 12, 45, .003, False),
}


def synth(case, seed, count=120):
    sigma, gain, drift, chance, enabled = CASES[case]
    # Separate RNGs keep the pulse schedule independent of the noise setting.
    rng, noise = random.Random(seed), random.Random(seed + 10000)
    data, truth = bytearray(), []
    for i in range(count):
        gap = rng.randint(250, 500)
        width = rng.choice((10, 16, 20, 30))
        kind = 1 if i % 3 == 0 else 2
        volume = rng.uniform(65, 110) if kind == 1 else rng.uniform(2, 6)
        start = len(data)//4 + 50
        if enabled:
            truth.append((start, kind, volume))
        for j in range(gap):
            t = len(data)//4
            shape = max(0, 1-abs(2*(t-start)/width-1)) if enabled else 0
            h = shape * gain * volume
            trend = drift * math.sin(t * math.tau / 16000)
            z = 512 + trend + h + noise.gauss(0, sigma)
            s = 512 - trend/2 + h*(.65 if kind == 1 else 1.15) + noise.gauss(0, sigma)
            if noise.random() < chance:
                if noise.randrange(2):
                    z += noise.randint(30, 100)
                else:
                    s += noise.randint(30, 100)
            data.extend(PAIR.pack(round(z), round(s)))
    return data, truth


def median5(data, gate=False):
    # The gate delays both channels by two samples. Use a robust quiet signal
    # and pass the centre pair unchanged for strong pulses confirmed on both channels.
    windows = [deque([512]*5, maxlen=5) for _ in range(2)]
    base = [512 << 16, 512 << 16]
    result = bytearray()
    for pair in PAIR.iter_unpack(data):
        for window, value in zip(windows, pair):
            window.append(value)
        med = [sorted(w)[2] for w in windows]
        if gate:
            residual = [(m << 16)-b for m,b in zip(med,base)]
            if min(residual) >= 6 << 16 and residual[0] >= 96 << 16:
                med = [w[2] for w in windows]
            else:
                for i,d in enumerate(residual):
                    base[i] += d >> 7
        result.extend(PAIR.pack(*med))
    return result


def score(events, truth):
    # Non-overlapping windows. Pick nearest onset without using class or height.
    # All unmatched detections, including duplicate triggers, remain false alarms.
    matched = set()
    correct = detected = 0
    errors = []
    cursor = 0
    for start, kind, volume in truth:
        while cursor < len(events) and events[cursor][1] < start-2:
            cursor += 1
        choices = []
        while cursor < len(events) and events[cursor][1] <= start+16:
            choices.append(cursor)
            cursor += 1
        if not choices:
            continue
        index = min(choices, key=lambda j: abs(events[j][1]-start))
        matched.add(index)
        event = events[index]
        errors.append(abs(event[4]/65536-volume))
        if kind == 2:
            detected += 1
            correct += event[2] == 2
    false_counts = sum(e[2] in (1, 2, 5) for j,e in enumerate(events) if j not in matched)
    return dict(true_events=len(truth), missed=len(truth)-len(matched),
                extra_triggers=len(events)-len(matched), extra_counts=false_counts,
                true_plt=sum(k == 2 for _,k,_ in truth), detected_plt=detected,
                correct_plt=correct, height_mae_fL=round(sum(errors)/len(errors),5) if errors else '')


def run(case, seed, mode, data, truth, path, lag=0):
    path.write_bytes(data)
    experimental = mode in ('adaptive','calibrated')
    args = [ROOT/'build'/('adaptive.exe' if experimental else 'baseline.exe'),path]
    if mode=='calibrated':
        # Separate mock measuring instrument: five readings of an 80 fL standard.
        # Never use test-event labels or peaks to derive gain.
        rng = random.Random(seed + 50000)
        peaks = [round(80 * CASES[case][1] + rng.gauss(0,6)) for _ in range(5)]
        ref_path = path.with_suffix('.ref')
        ref_path.write_text('80 ' + ' '.join(map(str,peaks)))
        args.append(ref_path)
        if lag:
            args.append(str(lag))
    proc = subprocess.run(args,capture_output=True,
                          timeout=30, check=False)
    rows = decode(proc.stdout)
    trailer = next(r for r in rows if r[0] in ('S','F'))
    if proc.returncode and not trailer[3]:
        proc.check_returncode()
    result = dict(case=case, seed=seed, mode=mode, samples=len(data)//4,
                  valid=int(trailer[0]=='S'), flags=trailer[1], peak=trailer[2], lost=trailer[3])
    if trailer[0]=='F':
        return result
    events = [r for r in rows if r[0]=='E']
    result.update(score(events,truth))
    if experimental: return result  # reference.py follows the original detector
    ref = list(reference(data))
    result['float_events'] = len(ref)
    if len(ref)==len(events):
        result['max_height_delta_fL'] = round(max((abs(r[1]-e[4]/65536)
            for r,e in zip(ref,events)),default=0),7)
    return result


if __name__ == '__main__':
    rows = []
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        for seed in (41, 88, 917):
            for case in CASES:
                data,truth = synth(case,seed)
                for name,stream in [('raw',data),('median5',median5(data)),('gate',median5(data,True)),('adaptive',data),('calibrated',data)]:
                    rows.append(run(case,seed,name,stream,truth,Path(tmp)/'challenge.bin'))
    out = ROOT/'build/dsp_challenge.csv'
    with out.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)
    print(out)
    for case in CASES:
        for mode in ('raw','median5','gate','adaptive','calibrated'):
            group=[r for r in rows if r['case']==case and r['mode']==mode]
            good=[r for r in group if r['valid']]
            print(case,mode,'valid',len(good),'lost',sum(r['lost'] for r in group),
                  'correct PLT / true PLT, extra counts, missed, extra triggers',
                  [sum(r[k] for r in good) for k in ('correct_plt','true_plt','extra_counts','missed','extra_triggers')])
