"""Adaptive replay regression. Build both --adaptive-replay variants first.
Windows checks host and FreeRTOS. Other platforms check host only.
Uses baseline_step fixtures unchanged. No timing or C++ equivalence claim.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

import baseline_step as base

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))
from uart_decoder import decode

RELEASE = 150000  # Sample pairs, between pulses 149 and 150 (zero based).
Q = 65536
RECOVERED, COUNT_ONLY = 1024, 2048


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(proc, control, mid):
    require(proc.returncode == 0, (proc.returncode, proc.stderr[-240:]))
    rows = decode(proc.stdout)
    events = [base.Event(*r[1:]) for r in rows if r[0] == "E"]
    n = len(base.ONSETS)
    require(n == 201 and len(events) == n, ("events", len(events)))
    summary = rows[n]
    flags = RECOVERED | COUNT_ONLY if mid else 0
    require(summary[:2] == ["S", flags] and summary[3:9] == [0, n, 0, n, 0, n],
            ("summary", summary))
    require(rows[n+1] == ["P", 0], "unexpected platelet correction")
    require(sum(r[3] for r in rows[n+2:] if r[:2] == ["H", 0]) == n-int(mid),
            "wrong number of sized RBCs")
    diagnostic = f"ADAPT skip=0 cap=0 tx=0 total={n} peak={summary[2]}"
    require(proc.stderr.decode().strip() == diagnostic, ("loss counters", proc.stderr))
    for i, (event, onset) in enumerate(zip(events, base.ONSETS)):
        require(abs(event.sample-onset) <= 2 and event.kind == base.RBC,
                ("onset or class", i, event))
        # Only the interrupted event may be counted without sizing.
        recovered = mid and i == 100
        require(event.confidence == (50 if recovered else 98), ("confidence", i, event))
        target = control[i].height if control else base.NOMINAL.height
        if not recovered:
            require(abs(event.height-target) <= Q//4, ("height", i, event, target))
    last = events[-1]
    ref = control[-1] if control else base.NOMINAL
    # The adaptive control spans 23 samples at 5 MSPS, versus 21 for reference.
    width = ref.width if control else 23*Q//5
    require(abs(last.width-width) <= 13108, ("sentinel width", last))
    require(abs(last.area-ref.area)*100 <= ref.area, ("sentinel area", last))
    return rows, events


def main():
    modes = ("host", "rtos") if sys.platform == "win32" else ("host",)
    names = ["hp_adaptive_"+fast+mode for fast in ("", "fast_") for mode in modes]
    binaries = [ROOT / "build" / (name+".exe") for name in names]
    for binary in binaries:
        require(binary.is_file(), f"Missing {binary}")
    print("Testing", *names, flush=True)
    runs = fixtures = 0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "stream.bin"
        for noisy in (False, True):
            quiet = base.generate(base.CONTROL, noisy)
            control = None
            for case in base.PRIMARY:
                data = base.generate(case, noisy)
                for release in ((False,) if case == base.CONTROL else (False, True)):
                    stream = data[:4*RELEASE]+quiet[4*RELEASE:] if release else data
                    path.write_bytes(stream)
                    label = (case.name, "noisy" if noisy else "clean",
                             "released" if release else "persistent")
                    gold = None
                    for binary in binaries:
                        try:
                            proc = subprocess.run([binary, path], capture_output=True, timeout=35)
                            rows, events = check(proc, control, case.start == base.MID)
                            if gold is None:
                                gold = rows
                            else:
                                require(rows == gold, "UART disagreement with standard host")
                        except Exception as error:
                            raise RuntimeError(f"{label} {binary.name}: {error}") from error
                        runs += 1
                    if case == base.CONTROL:
                        control = events
                    fixtures += 1
                    print(*label, "PASS", flush=True)
    require(fixtures == 34 and runs == 34*len(names), ("coverage", fixtures, runs))
    print(f"{fixtures} fixtures, {runs} executions passed. Replay only.")


if __name__ == "__main__":
    main()
