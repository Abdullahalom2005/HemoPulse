"""Black-box HemoPulse regression. Run python tests/baseline_step.py after building.
Exit 1 on any primary failure, including the known latch on the original host.
Pass --characterize to append informational cases that do not affect the exit code.
"""
import argparse
import binascii
import random
import struct
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "build" / "host.exe"
RBC, UNKNOWN = 1, 0
STEP, MID = 100000, 100610
ONSETS = tuple(1000 * k + 600 for k in range(200)) + (203620,)
SEED = 20270106


class Case(NamedTuple):
    name: str
    ch1: int = 0
    ch2: int = 0
    start: int = STEP


CONTROL = Case("control")
PRIMARY = [CONTROL, *(Case(f"Ch1+{n}", n) for n in (8, 12, 20, 40)),
           Case("Ch2+16", 0, 16), Case("Ch2+40", 0, 40),
           Case("both+20", 20, 20), Case("mid+20", 20, 0, MID)]
CHARACTERIZATION = [Case("Ch1+4", 4), Case("Ch1-20", -20), Case("Ch1-40", -40),
                    Case("ramp", 40), Case("wide"), Case("flatline")]


class Event(NamedTuple):
    sample: int
    kind: int
    confidence: int
    height: int
    scatter: int
    area: int
    width: int
    rebound: int


NOMINAL = Event(203620, RBC, 0, 5898240, 3833856, 23592960, 275251, 0)


def generate(case, noisy):
    rng = random.Random(SEED)
    sentinel = 209620 if case.name == "flatline" else ONSETS[-1]
    data = bytearray(4 * (sentinel + 20 + 1000))
    for t in range(len(data) // 4):
        width = 200 if case.name == "wide" and t // 1000 == 100 else 20
        pulse = (t < 200000 and 600 <= t % 1000 < 600 + width) or sentinel <= t < sentinel + 20
        z, s = (1952, 1448) if pulse else (512, 512)
        if t >= case.start:
            z += min(40, (t - STEP) * 40 // 100000) if case.name == "ramp" else case.ch1
            s += case.ch2
        if noisy:
            z += int(rng.random() * 7) - 3
            s += int(rng.random() * 7) - 3
        struct.pack_into("<HH", data, 4 * t, z, s)
    return data


def decode(output):
    events, summaries, faults = [], [], []
    hist = Counter()
    lengths = {"E": 8, "S": 11, "F": 3, "H": 3, "P": 1}
    for seq, line in enumerate(output.splitlines()):
        raw, star, crc = line.partition(b"*")
        if not star or len(crc) != 4 or int(crc, 16) != binascii.crc_hqx(raw, 0xffff):
            raise ValueError(f"CRC error at frame {seq}")
        number, tag, *fields = raw.decode("ascii").split(",")
        if int(number) != seq or len(fields) != lengths.get(tag):
            raise ValueError(f"bad sequence or layout at frame {seq}")
        values = tuple(map(int, fields))
        if tag == "E":
            events.append(Event(*values))
        elif tag == "S":
            summaries.append(values)
        elif tag == "F":
            faults.append(values)
        elif tag == "H":
            channel, index, count = values
            if channel not in (0, 1) or not 0 <= index < 256 or count < 0:
                raise ValueError(f"invalid histogram at frame {seq}")
            hist[channel] += count
    return events, summaries, faults, hist


def match(events, targets):
    # The 5-sample matching windows are disjoint. Keep the nearest event only.
    windows = {t + d: i for i, t in enumerate(targets) for d in range(-2, 3)}
    hits, extras = {}, []
    for event in events:
        i = windows.get(event.sample)
        if i is None:
            extras.append(event)
        elif i not in hits:
            hits[i] = event
        elif abs(event.sample - targets[i]) < abs(hits[i].sample - targets[i]):
            extras.append(hits[i])
            hits[i] = event
        else:
            extras.append(event)
    return hits, extras


def check(case, result, control):
    events, summaries, faults, hist = decode(result.stdout)
    errors = []
    if result.returncode:
        errors.append(f"exit={result.returncode}")
    if faults or len(summaries) != 1:
        errors.append(f"S count={len(summaries)}, F={faults}")
    flags, lost = (faults[0][0], faults[0][2]) if faults else ("-", "-")
    if len(summaries) == 1:
        flags, _, lost, total, _, rbc, plt, *_ = summaries[0]
        if lost or flags & (1 | 2 | 512) or (case == CONTROL and flags):
            errors.append("invalid flags/loss")
        if total != len(events):
            errors.append("S.total differs from E count")
        # GIANT (5) is included in the platelet histogram by statistics.c.
        accepted = (sum(e.kind == RBC for e in events),
                    sum(e.kind in (2, 5) for e in events))
        if (rbc, plt) != accepted or (hist[0], hist[1]) != accepted:
            errors.append("accepted E counts, S and H disagree")

    targets = list(ONSETS) if control is None else [control[i].sample for i in range(201)]
    if case.name == "flatline":
        targets[-1] = 209620
    hits, extras = match(events, targets)
    missed = set(range(201)) - hits.keys()
    wrong = {i for i, e in hits.items() if e.kind != (control[i].kind if control else RBC)}
    heights = {i for i, e in hits.items()
               if abs(e.height - (control[i] if control else NOMINAL).height) > 16384}
    exempt = {100} if case.start == MID else set()
    for label, indices in (("miss", missed), ("class", wrong), ("height", heights)):
        bad = indices - exempt
        if bad:
            errors.append(f"{label} first index={min(bad)}")
    allowed = (case != CONTROL and case.start == STEP and len(extras) == 1
               and extras[0].kind == UNKNOWN and 0 <= extras[0].sample - STEP < 512)
    if extras and not allowed:
        errors.append(f"unexpected extra at {extras[0].sample}")
    if 200 not in hits:
        errors.append("sentinel missing")
    else:
        final = hits[200]
        ref = control[200] if control else NOMINAL
        if abs(final.area - ref.area) * 100 > ref.area:
            errors.append("sentinel area")
        if abs(final.width - ref.width) > 13108:
            errors.append("sentinel width")
    metrics = (len(events), len(missed), len(extras), len(wrong), len(heights), flags, lost)
    return hits, metrics, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--characterize", action="store_true")
    args = parser.parse_args()
    if not HOST.is_file():
        parser.error(f"Missing {HOST}. Run python build.py first.")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="hemopulse-") as temp:
        path = Path(temp) / "input.bin"
        for noisy in (False, True):
            control = None
            print(f"\nNoise: {'+/-3, seed 20270106' if noisy else 'none'}")
            print("case          E  miss extra class height flags lost  result")
            for case in PRIMARY + (CHARACTERIZATION if args.characterize else []):
                info = case in CHARACTERIZATION
                metrics = ("-",) * 7
                try:
                    path.write_bytes(generate(case, noisy))
                    result = subprocess.run([str(HOST), str(path)], cwd=ROOT,
                                            capture_output=True, timeout=35)
                    if case != CONTROL and control is None:
                        decode(result.stdout)
                        raise ValueError("invalid paired control")
                    hits, metrics, errors = check(case, result, control)
                    if case == CONTROL and not errors:
                        control = hits
                except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                    errors = [str(exc)]
                status = "INFO" if info else ("FAIL" if errors else "PASS")
                if status == "FAIL":
                    failures += 1
                print(f"{case.name:<10} " + " ".join(f"{v:>{w}}" for v, w in
                      zip(metrics, (4, 5, 5, 5, 6, 5, 4))) + f"  {status}", flush=True)
                if errors:
                    print("  " + ", ".join(errors))
    print(f"\n{failures}/{2 * len(PRIMARY)} primary cases failed")
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(main())
