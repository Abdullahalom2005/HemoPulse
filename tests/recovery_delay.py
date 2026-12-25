"""Read-only characterization of the two existing HemoPulse executables.

Run: python tests/recovery_delay.py > recovery.csv
CSV goes to stdout, delay summaries also go to stderr. No recovery thresholds
are implemented. Exit 0 means the measurements completed, regardless of losses.
Exit 2 means a missing executable, invalid UART stream or other collection error.

All delays are sample counts at 5 MSPS. The matrix uses 100 rectangular pulses,
step at pulse index 20, and a platelet every fifth pulse (index 4 mod 5).
Each comparison uses identical noise, truth IDs and onset times. Controls remove
the disturbance, shorten a long top to 20, or shorten overlapping pulses to 8.
'fall' is the first sample after the rectangle. 'peak' is its midpoint.
Probe sweeps use a separate stream per delay, a mid-pulse step, and exactly
one subsequent RBC probe. Flat80 sweeps use one subsequent platelet and d
measured from the end of the flat top. Delay is a suffix of the tested grid,
not a continuous bound. 'never' means the final tested delay did not match.

miss and plt_miss count absent test detections. unmatched and plt_unmatched
also include missing controls. Feature errors count matched pulses with any
height, scatter, area or width error. Class errors are separate. Probe match
requires both detections, the expected class in both, matching time and all
four features, with zero extra events in the test run.
F frames are measurements, not transport errors.
"""
import binascii
import csv
import random
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

BUILD = Path(__file__).resolve().parents[1] / "build"
PROGRAMS = ("host", "model")
NOISE = (0, 1, 3, 6, 7, 8)
STEPS = (6, 8, 40, -40)
DELAYS = (16, 24, 32, 48, 63, 64, 65, 80, 96, 128, 160, 192, 224,
          230, 240, 250, 255, 256, 257, 288, 320, 384, 500, 600, 800, 1024)
RBC, PLT = 1, 2
PAIR = struct.Struct("<HH")


class Pulse(NamedTuple):
    t: int
    kind: int = RBC
    width: int = 20


class Change(NamedTuple):
    t: int
    channel: str
    delta: int
    duration: int = 0       # zero means permanent
    rail: int = -1          # -1 means additive step


class Event(NamedTuple):
    t: int
    kind: int
    confidence: int
    height: int
    scatter: int
    area: int
    width: int
    rebound: int


class Run(NamedTuple):
    events: list
    frame: str
    flags: int
    lost: int
    rc: int


def stream(pulses, noise, change=None):
    # Reset the same RNG for every control and experiment. Add overlapping
    # signals before ADC clipping. Force rail samples even in noisy runs.
    end = pulses[-1].t + pulses[-1].width + 1000
    z, s = [512] * end, [512] * end
    for p in pulses:
        a, b = (1440, 936) if p.kind == RBC else (128, 147)
        for t in range(p.t, p.t + p.width):
            z[t] += a
            s[t] += b
    if change:
        stop = min(end, change.t + change.duration) if change.duration else end
        channels = {"Ch1": (z,), "Ch2": (s,), "both": (z, s)}[change.channel]
        for channel in channels:
            for t in range(change.t, stop):
                channel[t] += change.delta
    rng = random.Random(20270106)
    data = bytearray(end * PAIR.size)
    for t in range(end):
        if noise:
            z[t] += int(rng.random() * (2 * noise + 1)) - noise
            s[t] += int(rng.random() * (2 * noise + 1)) - noise
        if change and change.rail >= 0 and change.t <= t < stop:
            for channel in channels:
                channel[t] = change.rail
        PAIR.pack_into(data, 4*t, min(4095, max(0, z[t])), min(4095, max(0, s[t])))
    return data


def decode(output, rc):
    lengths = {"E": 8, "S": 11, "F": 3, "H": 3, "P": 1}
    events, summaries = [], []
    for seq, line in enumerate(output.splitlines()):
        raw, star, crc = line.partition(b"*")
        expected = b"%04X" % binascii.crc_hqx(raw, 0xffff)
        if not star or crc.upper() != expected:
            raise ValueError(f"bad CRC at frame {seq}")
        number, tag, *fields = raw.decode("ascii").split(",")
        if number != str(seq) or lengths.get(tag) != len(fields):
            raise ValueError(f"bad sequence or layout at frame {seq}")
        values = tuple(map(int, fields))
        if tag == "E":
            events.append(Event(*values))
        elif tag in ("S", "F"):
            summaries.append((tag, values[0], values[2]))
    if len(summaries) != 1:
        raise ValueError(f"expected one S or F, got {len(summaries)}, exit={rc}")
    return Run(events, *summaries[0], rc)


def replay(path, data):
    # The file is closed before launching either process, including on Windows.
    path.write_bytes(data)
    runs = {}
    for name in PROGRAMS:
        proc = subprocess.run([str(BUILD / (name + ".exe")), str(path)],
                              capture_output=True, timeout=35)
        try:
            runs[name] = decode(proc.stdout, proc.returncode)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}; stderr={proc.stderr[:160]!r}") from exc
    return runs


def align(truth, events):
    # Every truth window is disjoint, even in the overlapping waveform.
    windows = {p.t + d: i for i, p in enumerate(truth) for d in range(-2, 3)}
    hits = {}
    for e in events:
        i = windows.get(e.t)
        if i is None:
            continue
        t = truth[i].t
        if i not in hits or abs(e.t - t) < abs(hits[i].t - t):
            hits[i] = e
    return hits


def compare(truth, ref, run, probe=None):
    control = align(truth, ref.events)
    actual = align(truth, run.events)
    counts = Counter(extra=len(run.events)-len(actual),
                     ctrl_extra=len(ref.events)-len(control))
    probe_ok = "" if probe is None else 0
    for i, pulse in enumerate(truth):
        a, b = control.get(i), actual.get(i)
        platelet = pulse.kind == PLT
        if a is None:
            counts["ctrl_miss"] += 1
        if b is None:
            counts["miss"] += 1
            counts["plt_miss"] += platelet
        if a is None or b is None:
            counts["unmatched"] += 1
            counts["plt_unmatched"] += platelet
            continue
        errors = {
            "height": abs(b.height-a.height) > 16384,
            "scatter": abs(b.scatter-a.scatter) > 16384,
            "area": 100 * abs(b.area-a.area) > abs(a.area),
            "width": abs(b.width-a.width) > 13108,
        }
        counts.update({key: int(value) for key, value in errors.items()})
        bad = any(errors.values())
        timing = abs(b.t-a.t) > 2
        counts["features"] += bad
        counts["timing"] += timing
        counts["class_diff"] += a.kind != b.kind
        counts["wrong_class"] += b.kind != pulse.kind
        ok = not bad and not timing and a.kind == b.kind == pulse.kind
        if platelet and not ok:
            counts["plt_unmatched"] += 1
        if i == probe:
            probe_ok = int(ok and counts["extra"] == 0)
    return counts, probe_ok


def suffix(results):
    # A successful late region must include every tested delay through the end.
    first = "never"
    for delay, ok in reversed(results):
        if not ok:
            break
        first = delay
    return first


METRICS = ("miss", "extra", "unmatched", "ctrl_miss", "ctrl_extra", "features",
           "height", "scatter", "area", "width", "timing", "class_diff",
           "wrong_class", "plt_miss", "plt_unmatched")
COLUMNS = ("case", "engine", "noise", "spacing", "channel", "step", "phase",
           "duration", "d", "truth", "platelets", "events", *METRICS,
           "frame", "flags", "lost", "exit", "ctrl_frame", "ctrl_flags",
           "ctrl_lost", "ctrl_exit", "probe_match", "suffix_d")


def measure(writer, path, label, noise, truth, controls, change=None,
            spacing="", phase="", delay="", probe=None):
    runs = replay(path, stream(truth, noise, change))
    outcomes = {}
    for name in PROGRAMS:
        ref, run = controls[name], runs[name]
        counts, ok = compare(truth, ref, run, probe)
        outcomes[name] = ok
        writer.writerow([label, name, noise, spacing, change.channel if change else "",
                         change.delta if change else "", phase,
                         change.duration if change else "", delay, len(truth),
                         sum(p.kind == PLT for p in truth), len(run.events),
                         *(counts[k] for k in METRICS), run.frame, run.flags,
                         run.lost, run.rc, ref.frame, ref.flags, ref.lost, ref.rc, ok, ""])
    return outcomes


def matrix(writer, path, noise):
    for spacing in (250, 300, 600):
        truth = [Pulse(600+i*spacing, PLT if i % 5 == 4 else RBC) for i in range(100)]
        controls = replay(path, stream(truth, noise))
        t = truth[20].t
        for step in STEPS:
            measure(writer, path, "cross", noise, truth, controls,
                    Change(t+10, "Ch1", step), spacing, "peak")
        if spacing != 250:
            continue
        # Anchor for one-factor variations: Ch1 +40, peak, 250 spacing.
        for channel in ("Ch2", "both"):
            measure(writer, path, "channel", noise, truth, controls,
                    Change(t+10, channel, 40), spacing, "peak")
        for phase, offset in (("rise", 0), ("fall", 20), ("before50", -50)):
            for step in STEPS:
                measure(writer, path, "timing", noise, truth, controls,
                        Change(t+offset, "Ch1", step), spacing, phase)
        for duration in (100, 300, 1000):
            measure(writer, path, "temporary", noise, truth, controls,
                    Change(t+10, "Ch1", 40, duration), spacing, "peak")
        for channel in ("Ch1", "Ch2"):
            for rail in (0, 4095):
                measure(writer, path, f"rail{rail}", noise, truth, controls,
                        Change(t+10, channel, 0, 300, rail), spacing, "peak")

    tail = [Pulse(850 + 250*i, PLT) for i in range(8)]
    controls = replay(path, stream([Pulse(600)] + tail, noise))
    for width in (20, 48, 64, 80, 200):
        measure(writer, path, f"flat{width}", noise,
                [Pulse(600, RBC, width)] + tail, controls, spacing=250)

    # Twenty onsets 12 samples apart, 20-sample widths. The paired control
    # shortens only these pulses to 8 samples, keeping their truth IDs.
    chain = [Pulse(600+12*i) for i in range(20)]
    tail = [Pulse(1100+250*i, PLT) for i in range(8)]
    short = [p._replace(width=8) for p in chain] + tail
    measure(writer, path, "overlap", noise, chain+tail,
            replay(path, stream(short, noise)), spacing=12)


def sweeps(writer, path, noise):
    scenarios = [(channel, step) for channel in ("Ch1", "Ch2", "both") for step in STEPS]
    results = {(ch, step, name): [] for ch, step in scenarios for name in PROGRAMS}
    flat = {name: [] for name in PROGRAMS}
    for d in DELAYS:
        truth = [Pulse(600), Pulse(610+d)]
        controls = replay(path, stream(truth, noise))
        for channel, step in scenarios:
            matches = measure(writer, path, "probe", noise, truth, controls,
                              Change(610, channel, step), phase="peak", delay=d, probe=1)
            for name in PROGRAMS:
                results[channel, step, name].append((d, matches[name]))
        platelet = Pulse(680+d, PLT)
        controls = replay(path, stream([Pulse(600), platelet], noise))
        matches = measure(writer, path, "flat80_probe", noise,
                          [Pulse(600, RBC, 80), platelet], controls,
                          phase="after_end", delay=d, probe=1)
        for name in PROGRAMS:
            flat[name].append((d, matches[name]))
    for name in PROGRAMS:
        results["flat80", "", name] = flat[name]
    for (ch, step, name), values in results.items():
        first = suffix(values)
        row = dict(case="delay_summary", engine=name, noise=noise, channel=ch,
                   step=step, suffix_d=first, phase="after_end" if ch=="flat80" else "peak")
        writer.writerow([row.get(key, "") for key in COLUMNS])
        print(f"{name:5} noise={noise} {ch:6} {step!s:>3}  suffix_d={first}", file=sys.stderr)


def main():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(COLUMNS)
    try:
        with tempfile.TemporaryDirectory(dir=BUILD, prefix="recovery_delay_") as directory:
            path = Path(directory) / "stream.bin"
            for noise in NOISE:
                matrix(writer, path, noise)
                sweeps(writer, path, noise)
                sys.stdout.flush()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"Collection error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
