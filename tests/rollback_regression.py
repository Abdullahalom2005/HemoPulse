"""Independent paired platelet regression. Run from the repository root.

    python tests/rollback_regression.py
    python tests/rollback_regression.py --exe build/adaptive.exe

A fresh process reads each stream. No recovery logic or firmware hooks.
The 315 default fixtures reproduce the original rollback experiment, including
60 short wide-pulse controls. Output goes to build/rollback_<exe>_<seed>.csv.
The first 16 columns follow rollback-results.csv. all_ok measures only the
four following platelets. regression_ok additionally rejects unexpected events
in the probe region, failed controls, queue losses and unsuccessful exits.
A flagged F on a disturbed stream is recorded separately and can coexist with
successful probes. This test does not certify validity of published counts,
classification of the preceding excursion, or absence of false recovery.

Exit 0 for success, 1 for regression, 2 for launch, timeout or UART errors.
--report-only suppresses exit 1, never exit 2.
"""
import argparse
import binascii
import csv
import random
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PAIR = struct.Struct("<HH")
FIELDS = {"E": 8, "S": 11, "P": 1, "H": 3, "F": 3}
PLT = 2


class Case(NamedTuple):
    case: str
    noise: int
    ch1: int
    ch2: int
    duration: object
    gap: int

    def starts(self):
        # Permanent shift at peak, gap measured from the original falling edge.
        end = 468 if self.case == "permanent" else 448 + self.duration
        return tuple(end + self.gap + 250*i for i in range(4))


def cases():
    for noise in (0, 3, 6, 7, 8):
        for gap in (4, 8, 16, 50, 128, 250):
            for width in (20, 48, 64, 80, 200):
                yield Case("wide", noise, 1440, 936, width, gap)
            for width in (100, 300, 1000):
                yield Case("temporary", noise, 40, 0, width, gap)
        for gap in (63, 128, 250):
            for z, s in ((40, 0), (0, 40), (40, 40)):
                yield Case("permanent", noise, z, s, "permanent", gap)
        for gap in (4, 50, 128):
            for width in (40, 48):
                yield Case("low_flat", noise, 48, 32, width, gap)


def streams(c, seed):
    rng = random.Random(seed)
    n = c.noise
    starts = c.starts()
    control, test = bytearray(), bytearray()
    permanent = c.case == "permanent"
    for t in range(starts[-1] + 180):
        z = 512 + int(rng.random() * (2*n+1)) - n
        s = 512 + int(rng.random() * (2*n+1)) - n
        if permanent and 448 <= t < 468:
            z += 1440
            s += 936
        if any(start <= t < start+20 for start in starts):
            z += 160
            s += 104
        control.extend(PAIR.pack(z, s))
        shifted = t >= 458 if permanent else 448 <= t < 448+c.duration
        if shifted:
            z += c.ch1
            s += c.ch2
        test.extend(PAIR.pack(z, s))
    return control, test


class Run(NamedTuple):
    events: list
    trailer: str
    flags: int
    lost: int
    rc: int


def decode(data, rc):
    frames = []
    for i, line in enumerate(data.splitlines()):
        raw, sep, crc = line.partition(b"*")
        if not sep or crc.upper() != b"%04X" % binascii.crc_hqx(raw, 0xffff):
            raise ValueError(f"CRC error at frame {i}")
        seq, tag, *fields = raw.decode("ascii").split(",")
        if seq != str(i) or len(fields) != FIELDS.get(tag):
            raise ValueError(f"sequence or field error at frame {i}")
        frames.append((tag, tuple(map(int, fields))))
    events = [v for tag, v in frames if tag == "E"]
    tags = "".join(tag for tag, _ in frames)
    tail = tags[len(events):]
    if not tags.startswith("E"*len(events)) or not (
            tail == "F" or (tail.startswith("SP") and not tail[2:].strip("H"))):
        raise ValueError("expected E frames then F or S/P/H")
    tag, summary = frames[len(events)]
    if tag == "S":
        if summary[3] != len(events):
            raise ValueError("S.total differs from number of events")
        counts = [0, 0]
        for _, (channel, index, count) in frames[len(events)+2:]:
            if channel not in (0, 1) or not 0 <= index < 256 or count < 0:
                raise ValueError("invalid histogram")
            counts[channel] += count
        if tuple(counts) != summary[5:7]:
            raise ValueError("histogram differs from S counts")
    elif not summary[0]:
        raise ValueError("F without fault flags")
    return Run(events, tag, summary[0], summary[2], rc)


def run(exe, path, data):
    path.write_bytes(data)
    proc = subprocess.run([str(exe), str(path)], cwd=ROOT, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=15)
    try:
        return decode(proc.stdout, proc.returncode)
    except ValueError as exc:
        raise ValueError(f"{exc}, exit={proc.returncode}, stderr={proc.stderr[:160]!r}") from exc


def match(events, starts):
    # Reserve each event once. A missing probe retains its own position.
    remaining = list(events)
    found = []
    for start in starts:
        e = min(remaining, key=lambda v: abs(v[0]-start), default=None)
        if e is not None and abs(e[0]-start) <= 2:
            remaining.remove(e)
            found.append(e)
        else:
            found.append(None)
    return found, remaining


def score(c, control, test, label, seed):
    starts = c.starts()
    ref, unused = match(control.events, starts)
    obs, other = match(test.events, starts)
    before = sum(e[0] < starts[0]-2 for e in other)
    extra = len(other)-before
    ctrl_extra = sum(e[0] >= starts[0]-2 for e in unused)
    bad = sum(x is None or x[1] != PLT for x in ref)
    misses = wrong = features = 0
    details = {}
    checks = []
    for j, (start, x, y) in enumerate(zip(starts, ref, obs)):
        errors = []
        if x is None or x[1] != PLT:
            errors.append("control")
        if y is None:
            misses += 1
            errors.append("missing")
        elif y[1] != PLT:
            wrong += 1
            errors.append("class")
        if x is not None and y is not None:
            failed = [name for name, delta, limit in (
                ("height", abs(y[3]-x[3]), 16384),
                ("scatter", abs(y[4]-x[4]), 16384),
                ("area", 100*abs(y[5]-x[5]), abs(x[5])),
                ("width", abs(y[6]-x[6]), 13108)) if delta > limit]
            features += int(bool(failed))
            errors.extend(failed)
        details[f"probe{j}_sample"] = start
        details[f"probe{j}_result"] = "+".join(errors) or "ok"
        checks.append(not errors)
    ctrl_ok = (not bad and not ctrl_extra and control.trailer == "S"
               and not (control.flags & 515) and control.rc == control.lost == 0)
    ok = (all(checks) and ctrl_ok and not extra and test.rc == test.lost == 0
          and not (test.flags & 515))
    return dict(**c._asdict(), detector=label, control_bad=bad, missed=misses,
                wrong_class=wrong, wrong_features=features, first_ok=int(checks[0]),
                all_ok=int(all(checks)), flags=test.flags, events_before_probe=before,
                extra_after=extra, seed=seed, trailer=test.trailer, lost=test.lost,
                exit_code=test.rc, control_flags=control.flags, control_lost=control.lost,
                control_exit=control.rc, control_trailer=control.trailer,
                control_extra=ctrl_extra, regression_ok=int(ok), **details)


def main():
    parser = argparse.ArgumentParser(description="Paired platelet recovery regression")
    parser.add_argument("--exe", type=Path, default=Path("build/host.exe"))
    parser.add_argument("--seed", type=int, default=20270106)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    exe = (ROOT / args.exe).resolve()
    if not exe.is_file():
        parser.error(f"missing executable {exe}")
    BUILD.mkdir(exist_ok=True)
    label = {"host": "original", "adaptive": "adaptive"}.get(exe.stem, exe.stem)
    output = BUILD / f"rollback_{exe.stem}_{args.seed}.csv"
    rows = []
    with TemporaryDirectory(dir=BUILD, prefix="platelets_") as folder:
        path = Path(folder) / "pairs.bin"
        for c in cases():
            paired, disturbed = streams(c, args.seed)
            for role, blob in (("control", paired), ("disturbed", disturbed)):
                try:
                    result = run(exe, path, blob)
                except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                    parser.error(f"{c} {role} {exc}")
                if role == "control":
                    ref = result
                else:
                    rows.append(score(c, ref, result, label, args.seed))
        tmp = Path(folder) / "results.csv"
        with tmp.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(output)
    groups = {}
    for row in rows:
        group = row["case"]
        if group == "wide":
            group = "wide>=64" if row["duration"] >= 64 else "wide<64"
        totals = groups.setdefault(group, Counter())
        totals["cases"] += 1
        for key in ("all_ok", "missed", "wrong_class", "wrong_features", "regression_ok"):
            totals[key] += row[key]
    print("Group        matched/cases  missed  class  features  passed")
    for group, t in groups.items():
        print(f"{group:12} {t['all_ok']:3}/{t['cases']:<5} {t['missed']:6}"
              f" {t['wrong_class']:6} {t['wrong_features']:9} {t['regression_ok']:7}")
    passed = sum(row["regression_ok"] for row in rows)
    print(f"{passed}/{len(rows)} cases passed. Details in {output}")
    return int(not args.report_only and passed != len(rows))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
